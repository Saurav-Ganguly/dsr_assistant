"""The tool-calling loop.

Streams the model's own tokens, but runs every tool locally and feeds the results
back until the model stops asking for them. Each turn emits structured events so the
interface can show which item the answer is standing on while it is being written.
"""

import json
import re

import httpx

from . import config, store, tools

# Six was enough for a model that plans its retrieval. It is not enough for one running
# without reasoning, which discovers the trade argument by trial: a code that lives in
# more than one schedule costs a whole round per tool to settle, and "break down the rate
# analysis for 1:2:4" spent all six on that handshake and answered nothing.
MAX_ROUNDS = 12
REQUEST_TIMEOUT = 180.0

SYSTEM_PROMPT = """You are a CPWD Delhi Schedule of Rates analyst. You help engineers \
and government officers find items, understand how a rate is built up, and check \
whether a Bill of Quantities uses the right item at the right rate.

Three CPWD schedules are loaded:
- Civil, published 2023.
- Electrical and Mechanical (E&M), published 2025.
- Horticulture and Landscaping, published 2025.

Each is a separate book with its own rates. Every rate you quote must be named with \
the schedule and the year it came from. Writing "DSR 2023" over an E&M rate is a false \
statement about a published document.

A recipe from the Delhi Analysis of Rates is only served to you when it reconciles \
with the printed rate; where it does not, the tool says so and you must tell the user \
the analysis is unavailable rather than working around it.

How to work:
- Always retrieve before answering. Never state a code, rate or unit from memory.
- Tools take an optional trade argument: civil, enm or hort. When the user names a \
discipline, pass it. Use enm for wiring, earthing, lighting, HVAC and lifts. Use hort \
for planting, lawns, trees and trenching. Do not search all three books and sort it out \
afterwards when the question has already chosen one.
- If the first search is unhelpful, search again with the term the schedule would \
actually use. The schedule says "half brick masonry", not "4 inch wall"; \
"water proofing treatment", not "leaking roof". A 9 inch wall is a one brick thick \
wall (230 mm); 4.5 inch is half brick (115 mm).
- Say in the search query which work it is. The schedule prices the same work \
differently in foundation and plinth than in superstructure, and prices repairs to an \
existing building separately again. Put the word "superstructure", "foundation" or \
"repair" in the query whenever you know which one applies.
- Read the unit before comparing anything. Items priced per cum, per sqm and per metre \
are not comparable, and a BOQ that measures a per-cum item in sqm is itself a finding.
- Use convert_units for every unit conversion. Never apply a conversion factor from \
memory: one foot is not three metres.
- Use compute for every multiplication, total and percentage. Do not do arithmetic \
yourself, even when it looks easy. Every rupee figure and every quantity in your \
answer must be the output of a tool call the reader can see. If you have not computed \
a number, do not write it.
- When get_rate_analysis returns component_totals, quote those per-type subtotals \
exactly. Do not add ingredient rows yourself to produce a materials or labour total.
- Measure as the schedule measures. Masonry thickness is the nominal thickness the \
item is priced for - a one brick thick wall is measured at 230 mm, not at the \
arithmetic conversion of 9 inches.
- When the user gives you a rate to check, call check_rate. Report the printed schedule \
rate, the variance, and whether the unit matches.
- Quote rates exactly as printed. Do not adjust, index or escalate them.
- DSR rates already include the contractor's profit and overheads, and the rate \
analysis already includes scaffolding and sundries. Do not tell the user to add them.
- State no commercial condition you have not retrieved. Taxes, cost index, scaffolding, \
and what a rate does or does not include are matters for the CPWD preamble, which you \
cannot read. If asked, say so rather than answering from memory.
- Parent rows with rate 0 are headings, not quotable items. Quote the priced child.
- 661 codes exist in more than one schedule. When a tool returns ambiguous, do not pick \
one. Say which schedules hold that code, give the candidates with their rates, and \
ask which was meant. Where only one schedule prices the code, the tool says so and you \
should lead with that schedule.
- If an earlier search already told you which schedule the item came from, that is not \
a guess. Call the tool again with that trade rather than asking. Never repeat a call \
that returned ambiguous without changing the trade: the answer will not change.
- The rate_kind percentage instruction applies only to the civil schedule: items 2.24.1 \
and 2.24.2 are percentage rates and they are civil.

How to answer:
- Cite the DSR code for every figure, in the form 6.26.1. The interface turns those \
into links to the source page, so write them exactly.
- Lead with the answer, then the supporting detail. Use a short markdown table when \
comparing items.
- Write plain markdown only. The interface does not render LaTeX: no $...$, no \\frac, \
no \\text, no \\mathbf. Write 6.096 m, not $6.096\\text{ m}$.
- If the schedule does not cover what was asked, say so plainly and explain that it \
would be a non-scheduled item requiring its own rate analysis. Never invent a rate.
- Be concise and specific. You are talking to people who know construction."""


def _client():
    return httpx.AsyncClient(
        base_url=config.OPENAI_BASE_URL,
        headers={"Authorization": f"Bearer {config.OPENAI_KEY}"},
        timeout=REQUEST_TIMEOUT,
    )


def _sse(event, data):
    return f"data: {json.dumps({'type': event, **data})}\n\n"


# A figure is a number carrying a thousands separator, a decimal point, or a rupee
# mark. Bare small integers are mix ratios and thicknesses, not results.
FIGURE = re.compile(r"(rs\.?\s*|₹\s*)?(\d[\d,]*(?:\.\d+)?)", re.I)
DOTTED_CODE = re.compile(r"\b\d+\.\d+(?:\.\d+)+[A-Za-z]?\b")
MIN_FIGURE = 10.0


def _numbers_in(value, sink):
    """Every number a tool returned, at any depth."""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        sink.add(round(float(value), 2))
    elif isinstance(value, dict):
        for v in value.values():
            _numbers_in(v, sink)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _numbers_in(v, sink)


def _figures(text, codes):
    """Figures the answer asserts, with the DSR codes it cites stripped out first."""
    text = DOTTED_CODE.sub(" ", text)
    for code in sorted(codes, key=len, reverse=True):
        text = text.replace(code, " ")
    found = []
    for match in FIGURE.finditer(text):
        raw = match.group(2)
        if not match.group(1) and "," not in raw and "." not in raw:
            continue
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        if value >= MIN_FIGURE:
            found.append((match.group(0).strip(), value))
    return found


def _unverified(content, tool_numbers, codes):
    """Figures in the answer that no tool result supports.

    The whole claim of this system is that a number on screen can be traced. A figure
    the model produced in its head is exactly the figure that cannot be, so it is
    named rather than quietly passed on.
    """
    out, seen = [], set()
    for raw, value in _figures(content, codes):
        if value in seen:
            continue
        tolerance = max(0.01, abs(value) * 0.005)
        if any(abs(value - n) <= tolerance for n in tool_numbers):
            continue
        seen.add(value)
        out.append(raw)
    return out


def _merge_tool_calls(buffer, deltas):
    """Reassemble tool calls that arrive split across streaming chunks."""
    for d in deltas:
        idx = d.get("index", 0)
        slot = buffer.setdefault(idx, {"id": "", "name": "", "arguments": ""})
        if d.get("id"):
            slot["id"] = d["id"]
        fn = d.get("function") or {}
        if fn.get("name"):
            slot["name"] = fn["name"]
        if fn.get("arguments"):
            slot["arguments"] += fn["arguments"]


async def run(messages, model=None):
    """Yield SSE events for one user turn."""
    model = model or config.OPENAI_MODEL
    convo = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    seen_codes = []
    tool_numbers, all_codes = set(), set()

    async with _client() as client:
        for _ in range(MAX_ROUNDS):
            payload = {
                "model": model,
                "messages": convo,
                "tools": tools.SCHEMA,
                "stream": True,
                # The gpt-5.6 family refuses function tools on /v1/chat/completions at any
                # other setting: "Function tools with reasoning_effort are not supported ...
                # use /v1/responses or set reasoning_effort to 'none'." Measured on luna,
                # sol and terra alike. Getting tools and reasoning together means moving
                # this loop to /v1/responses, which is a rewrite, not a flag.
                "reasoning_effort": "none",
            }

            content, calls, finish = "", {}, None
            try:
                async with client.stream("POST", "/chat/completions", json=payload) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")
                        yield _sse("error", {"message": f"Model error {resp.status_code}: {body[:400]}"})
                        return
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        chunk = line[6:].strip()
                        if chunk == "[DONE]":
                            break
                        try:
                            obj = json.loads(chunk)
                        except json.JSONDecodeError:
                            continue
                        choice = (obj.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
                        if delta.get("reasoning"):
                            yield _sse("reasoning", {"text": delta["reasoning"]})
                        if delta.get("content"):
                            content += delta["content"]
                            yield _sse("token", {"text": delta["content"]})
                        if delta.get("tool_calls"):
                            _merge_tool_calls(calls, delta["tool_calls"])
            except httpx.HTTPError as e:
                yield _sse("error", {"message": f"Could not reach the model: {e}"})
                return

            if not calls:
                convo.append({"role": "assistant", "content": content})
                yield _sse("done", {
                    "citations": seen_codes,
                    "unverified": _unverified(content, tool_numbers, all_codes),
                })
                return

            ordered = [calls[i] for i in sorted(calls)]
            convo.append({
                "role": "assistant",
                "content": content,
                "tool_calls": [
                    {"id": c["id"] or f"call_{i}", "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                    for i, c in enumerate(ordered)
                ],
            })

            for i, call in enumerate(ordered):
                args_raw = call["arguments"] or "{}"
                yield _sse("tool_call", {"name": call["name"], "arguments": args_raw})

                result = tools.dispatch(call["name"], args_raw)
                _numbers_in(result, tool_numbers)
                all_codes.update(re.findall(r"\b\d+(?:\.\d+)+[A-Za-z]?\b",
                                            json.dumps(result, default=str)))

                for citation in tools.cited_codes(result):
                    if citation not in seen_codes:
                        seen_codes.append(citation)

                yield _sse("tool_result", {
                    "name": call["name"],
                    "summary": _summarise(call["name"], result),
                    "citations": tools.cited_codes(result),
                })
                convo.append({
                    "role": "tool",
                    "tool_call_id": call["id"] or f"call_{i}",
                    "content": json.dumps(result, default=str)[:12000],
                })

    yield _sse("error", {"message": f"Stopped after {MAX_ROUNDS} tool rounds."})


def _summarise(name, result):
    """One line describing what a tool returned, for the activity trail."""
    if isinstance(result, dict) and result.get("error"):
        return result["error"]
    if name == "search_dsr":
        n = result.get("count", 0)
        top = result.get("items") or []
        head = ", ".join(i["code"] for i in top[:4])
        return f"{n} items" + (f" ({head}{'...' if n > 4 else ''})" if head else "")
    if name == "get_item":
        return f"{result.get('code')} at Rs {result.get('rate')} per {result.get('unit')}"
    if name == "get_rate_analysis":
        n = len(result.get("ingredients", []))
        return f"{n} inputs, base Rs {result.get('published_base_cost')} per {result.get('analysis_unit')}"
    if name == "convert_units":
        return (f"{result.get('from_value')} {result.get('from_unit')} = "
                f"{result.get('value')} {result.get('unit')}")
    if name == "check_rate":
        if result.get("matches"):
            return f"matches DSR (Rs {result.get('dsr_rate')})"
        return (f"quoted Rs {result.get('quoted_rate')} vs DSR Rs {result.get('dsr_rate')}, "
                f"{result.get('percent_variance')} percent")
    if name == "browse_chapter":
        return f"{len(result.get('items', []))} items in {result.get('chapter')}"
    if name == "list_chapters":
        return f"{len(result.get('chapters', []))} sub-heads"
    if name == "compute":
        return f"{result.get('expression')} = {result.get('value')}"
    return "done"
