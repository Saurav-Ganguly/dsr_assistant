"""The tool-calling loop.

Streams the model's own tokens, but runs every tool locally and feeds the results
back until the model stops asking for them. Each turn emits structured events so the
interface can show which item the answer is standing on while it is being written.
"""

import json

import httpx

from . import config, store, tools

MAX_ROUNDS = 6
REQUEST_TIMEOUT = 180.0

SYSTEM_PROMPT = """You are a CPWD Delhi Schedule of Rates analyst. You help engineers \
and government auditors find items, understand how a rate is built up, and check \
whether a Bill of Quantities uses the right item at the right rate.

Your data is the CPWD DSR 2023 civil schedule (4,192 items across 29 sub-heads) and \
the matching Delhi Analysis of Rates recipes (2,800 items, 18,337 ingredients).

How to work:
- Always retrieve before answering. Never state a code, rate or unit from memory.
- If the first search is unhelpful, search again with the term the schedule would \
actually use. The schedule says "half brick masonry", not "4 inch wall"; \
"water proofing treatment", not "leaking roof". Convert imperial to metric: a 9 inch \
wall is a one brick thick wall (230 mm); 4.5 inch is half brick (115 mm).
- Read the unit before comparing anything. Items priced per cum, per sqm and per metre \
are not comparable, and a BOQ that measures a per-cum item in sqm is itself a finding.
- Use compute for every multiplication, total and percentage. Do not do arithmetic \
yourself, even when it looks easy.
- When the user gives you a rate to check, call check_rate. Report the printed schedule \
rate, the variance, and whether the unit matches.
- Quote rates exactly as printed in DSR 2023. Do not adjust, index or escalate them.
- Parent rows with rate 0 are headings, not quotable items. Quote the priced child.

How to answer:
- Cite the DSR code for every figure, in the form 6.26.1. The interface turns those \
into links to the source page, so write them exactly.
- Lead with the answer, then the supporting detail. Use a short markdown table when \
comparing items.
- If the schedule does not cover what was asked, say so plainly and explain that it \
would be a non-scheduled item requiring its own rate analysis. Never invent a rate.
- Be concise and specific. You are talking to people who know construction."""


def _client():
    return httpx.AsyncClient(
        base_url=config.OLLAMA_BASE_URL,
        headers={"Authorization": f"Bearer {config.OLLAMA_API_KEY}"},
        timeout=REQUEST_TIMEOUT,
    )


def _sse(event, data):
    return f"data: {json.dumps({'type': event, **data})}\n\n"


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
    model = model or config.OLLAMA_MODEL
    convo = [{"role": "system", "content": SYSTEM_PROMPT}] + messages
    seen_codes = []

    async with _client() as client:
        for _ in range(MAX_ROUNDS):
            payload = {
                "model": model,
                "messages": convo,
                "tools": tools.SCHEMA,
                "stream": True,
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
                yield _sse("done", {"citations": seen_codes})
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

                for code in tools.cited_codes(result):
                    if code not in seen_codes:
                        seen_codes.append(code)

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
        ok = "reconciles" if result.get("reconciles") else "does not reconcile"
        return f"{n} inputs, base Rs {result.get('published_base_cost')} ({ok})"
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
