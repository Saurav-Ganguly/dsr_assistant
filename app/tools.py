"""The agent's tools.

Division of labour, and the reason this file exists: the model chooses what to look
up and how to explain it, but never supplies a number. Every rate here is read from
the schedule and every total is computed in Python. A tool result is the only place
a rupee figure may come from.
"""

import json
import re

from . import config, retrieval, store, trades, units

CHAPTER_CACHE = None

# A DAR recipe is written per 10 sqm or per 100 sqm as often as per unit, and the
# multiplier lives in the unit string. Reading it is what makes the recipe
# comparable to the printed schedule rate.
UNIT_NOUNS = {"nos": "each", "no": "each", "number": "each", "m": "metre", "rm": "metre"}

# Base cost sits below the schedule rate because the CPWD loadings have not been
# applied yet: the common case is exactly rate/1.4225, the next is rate itself.
# Anything outside this band is not the same item, whatever the code says.
RECONCILE_BAND = (0.3, 1.3)


def _unit_basis(text):
    """Split a unit string such as '10 sqm' into its multiplier and its noun."""
    text = (text or "").strip().lower().rstrip(".")
    match = re.match(r"^([\d.]+)\s*(.+)$", text)
    if match:
        try:
            multiplier = float(match.group(1))
        except ValueError:
            multiplier = 1.0
        noun = match.group(2)
    else:
        multiplier, noun = 1.0, text
    noun = noun.strip().rstrip(".")
    return (multiplier or 1.0), UNIT_NOUNS.get(noun, noun)


def _resolve(code, trade=None):
    """Which trades price this code, in registry order."""
    conn = store.db()
    try:
        if trade is not None:
            t = trades.get(trade)
            found = conn.execute(
                f"SELECT 1 FROM {t.items} WHERE code = ?", (code,)
            ).fetchone()
            return [trade] if found else []
        keys = []
        for key in trades.TRADES:
            t = trades.get(key)
            if conn.execute(
                f"SELECT 1 FROM {t.items} WHERE code = ?", (code,)
            ).fetchone():
                keys.append(key)
        return keys
    finally:
        conn.close()


def _cite(code, trade=trades.DEFAULT):
    """Attach the source page so any quoted rate can be opened in the PDF."""
    page = store.page_for(code, trade=trade)
    if not page:
        return None
    t = trades.get(trade)
    return {"trade": trade, "edition": t.edition, "volume": page["volume"], "page": page["page"]}


def search_dsr(query, trade=None, limit=8, include_carriage=False):
    """Hybrid search over the schedule."""
    if trade is not None and trade not in trades.TRADES:
        known = ", ".join(trades.TRADES)
        return {"error": f"Unknown trade '{trade}'. Known trades: {known}."}
    hits = retrieval.search(query, trade=trade, limit=int(limit), include_carriage=include_carriage)
    return {
        "query": query,
        "count": len(hits),
        "items": [
            {
                "code": h["code"],
                "description": h["full_description"],
                "unit": h["unit"],
                "rate": h["rate"],
                "matched_by": h.get("retrieved_by", ""),
                "source": _cite(h["code"], trade=h["trade"]),
                "trade": h["trade"],
                "trade_label": h["trade_label"],
                "edition": h["edition"],
            }
            for h in hits
        ],
    }


def _get_one_item(code, trade):
    """Schedule entry for one code in one trade."""
    t = trades.get(trade)
    conn = store.db()
    columns = (
        "i.code, i.description, i.full_description, i.unit, i.rate, "
        "i.parent_code, i.parent_description, s.name AS chapter, s.number AS chapter_no"
    )
    if trade == "civil":
        columns += ", i.rate_kind"
    row = conn.execute(
        f"""SELECT {columns}
            FROM {t.items} i
            LEFT JOIN {t.sub_heads} s ON s.id = i.sub_head_id
            WHERE i.code = ?""",
        (code,),
    ).fetchone()
    if not row:
        conn.close()
        return None

    children = conn.execute(
        f"""SELECT code, description, unit, rate FROM {t.items}
            WHERE parent_code = ? ORDER BY LENGTH(code), code LIMIT 40""",
        (code,),
    ).fetchall()
    has_recipe = conn.execute(
        f"SELECT 1 FROM {t.recipes} WHERE dsr_code = ?", (code,)
    ).fetchone() is not None
    conn.close()

    quarantine = retrieval.quarantined()
    priced = (row["rate"] or 0) > 0
    out = {
        "code": row["code"],
        "description": row["full_description"] or row["description"],
        "unit": row["unit"],
        "rate": row["rate"],
        "priced": priced,
        "chapter": f"{row['chapter_no']} {row['chapter']}" if row["chapter"] else None,
        "parent_code": row["parent_code"],
        "is_header_row": not priced,
        "has_rate_analysis": has_recipe,
        "source": _cite(code, trade=trade),
        "children": [
            {"code": c["code"], "description": c["description"],
             "unit": c["unit"], "rate": c["rate"]}
            for c in children
        ],
        "trade": trade,
        "trade_label": t.label,
        "edition": t.edition,
    }
    if trade == "civil":
        out["rate_kind"] = row["rate_kind"] or "rupees"
    if trade == "civil" and code in quarantine:
        out["warning"] = (
            "This row's stored rate came from the cement-consumption appendix, not "
            "the rate schedule. Do not quote it."
        )
    return out


def _how_to_resolve(keys):
    """Name the mechanism that settles an ambiguity, not only the escalation path.

    Refusing to guess is the point, but the refusal used to describe one way out - ask
    the user. A caller that had already established the schedule from its own search had
    no instruction covering that case, so it retried the same bare call until it ran out
    of rounds. Saying how to specify does not weaken the refusal: the caller may pass a
    trade it has actually retrieved, and must still ask when it has not.
    """
    return f" If you already know which one, call again with trade set to one of: {', '.join(keys)}."


def get_item(code, trade=None):
    """Everything the schedule holds for one code, including its children."""
    code = code.strip()

    if trade is not None and trade not in trades.TRADES:
        known = ", ".join(trades.TRADES)
        return {"error": f"Unknown trade '{trade}'. Known trades: {known}."}

    resolved = _resolve(code, trade=trade)

    if trade is not None and not resolved:
        t = trades.get(trade)
        return {"error": f"No {t.label} item with code {code}."}

    if not resolved:
        return {"error": f"No DSR item with code {code}."}

    if len(resolved) == 1:
        return _get_one_item(code, resolved[0])

    candidates = [_get_one_item(code, k) for k in resolved]
    priced = [c for c in candidates if c["priced"]]
    labels = [c["trade_label"] for c in candidates]

    if len(priced) > 1:
        error = (
            f"Code {code} is priced in more than one CPWD schedule. "
            "Ask which schedule is meant before quoting a rate."
        )
    elif len(priced) == 1:
        p = priced[0]
        unpriced = [c["trade_label"] for c in candidates if not c["priced"]]
        others = f"; {', '.join(unpriced)} use it as a heading" if unpriced else ""
        error = (
            f"Only the {p['trade_label']} schedule prices {code}, "
            f"at Rs {p['rate']:,.2f} per {p['unit']}{others}. "
            "Which schedule did you mean?"
        )
    else:
        error = (
            f"Code {code} appears in {', '.join(labels)} but is an unpriced heading "
            "in every schedule that lists it. Which schedule did you mean?"
        )

    return {
        "code": code,
        "ambiguous": True,
        "error": error + _how_to_resolve(resolved),
        "candidates": candidates,
    }


def item_count(trade):
    """Total rows in the schedule table for one trade."""
    t = trades.get(trade)
    conn = store.db()
    total = conn.execute(f"SELECT COUNT(*) FROM {t.items}").fetchone()[0]
    conn.close()
    return total


def _analysis_note(trade):
    """Count how many items in this trade have a recipe."""
    t = trades.get(trade)
    total = item_count(trade)
    conn = store.db()
    with_recipe = conn.execute(
        f"""SELECT COUNT(DISTINCT i.id) FROM {t.items} i
            JOIN {t.recipes} r ON r.dsr_code = i.code"""
    ).fetchone()[0]
    conn.close()
    return f"{with_recipe:,} of {total:,} {t.label} items have one. Non-scheduled items never do."


def _get_one_rate_analysis(code, trade):
    """Rate analysis for one code in one trade."""
    t = trades.get(trade)
    conn = store.db()
    recipe = conn.execute(
        f"SELECT unit, total_base_cost FROM {t.recipes} WHERE dsr_code = ?", (code,)
    ).fetchone()
    if not recipe:
        conn.close()
        return {
            "code": code,
            "error": "No DAR rate analysis published for this code.",
            "note": _analysis_note(trade),
            "trade": trade,
            "trade_label": t.label,
            "edition": t.edition,
        }

    rows = conn.execute(
        f"""SELECT component_type, basic_rate_code, description, quantity, unit, amount
           FROM {t.ingredients} WHERE dsr_code = ?
           ORDER BY component_type, basic_rate_code""",
        (code,),
    ).fetchall()
    item = conn.execute(
        f"SELECT rate, unit FROM {t.items} WHERE code = ?", (code,)
    ).fetchone()
    conn.close()

    ingredients = [
        {
            "type": r["component_type"],
            "ref": r["basic_rate_code"],
            "description": r["description"],
            "quantity": r["quantity"],
            "unit": r["unit"],
            "amount": round(r["amount"] or 0.0, 2),
        }
        for r in rows
    ]
    computed = round(sum(i["amount"] for i in ingredients), 2)
    base = round(recipe["total_base_cost"] or 0.0, 2)

    out = {
        "code": code,
        "analysis_unit": recipe["unit"],
        "ingredient_total": computed,
        "published_base_cost": base,
        "internally_consistent": abs(computed - base) <= max(1.0, 0.01 * base),
        "schedule_rate": item["rate"] if item else None,
        "schedule_unit": item["unit"] if item else None,
        "source": _cite(code, trade=trade),
        "trade": trade,
        "trade_label": t.label,
        "edition": t.edition,
    }
    out.update(_reconcile(recipe["unit"], base, item))

    if not out["reliable"]:
        out["error"] = (
            "The rate analysis stored against this code does not reconcile with its "
            "printed schedule rate, so it is not reliably the analysis for this item. "
            "Do not quote it. State that the analysis is unavailable for this code."
        )
        return out

    out["ingredients"] = ingredients
    out["component_totals"] = _component_totals(ingredients)
    out["note"] = ("Base cost is the sum of inputs, before the CPWD loadings that "
                   "produce the published schedule rate.")
    return out


def get_rate_analysis(code, trade=None):
    """The DAR recipe: every labour, material and carriage input behind a rate."""
    code = code.strip()

    if trade is not None and trade not in trades.TRADES:
        known = ", ".join(trades.TRADES)
        return {"error": f"Unknown trade '{trade}'. Known trades: {known}."}

    resolved = _resolve(code, trade=trade)

    if trade is not None and not resolved:
        t = trades.get(trade)
        return {
            "code": code,
            "error": f"No {t.label} rate analysis with code {code}.",
            "note": _analysis_note(trade),
        }

    if not resolved:
        return {"code": code, "error": "No DSR rate analysis with this code."}

    if len(resolved) == 1:
        return _get_one_rate_analysis(code, resolved[0])

    return {
        "code": code,
        "ambiguous": True,
        "error": (
            f"Code {code} has a rate analysis in more than one CPWD schedule. "
            "Ask which schedule is meant before reading the build-up."
            + _how_to_resolve(resolved)
        ),
        "candidates": [
            {"trade": k, "trade_label": trades.get(k).label}
            for k in resolved
        ],
    }


def _component_totals(ingredients):
    """Subtotal per component type, kept only for types that have rows."""
    totals = {}
    for i in ingredients:
        totals[i["type"]] = round(totals.get(i["type"], 0.0) + i["amount"], 2)
    return totals


def _reconcile(analysis_unit, base, item):
    """Test the recipe against the printed rate before letting the model read it.

    The DAR extraction mis-links some recipes: 13.4.1 is 12 mm plaster at Rs 357.35
    per sqm, but the recipe filed under it is priced per cum and contains 20 mm stone
    aggregate and a vibrator. Both tells are checkable. If the unit noun disagrees
    with the schedule, or the cost per schedule unit is nowhere near the rate, the
    recipe belongs to some other item.
    """
    rate = float(item["rate"]) if item and item["rate"] else 0.0
    if not rate or not base:
        return {"reliable": False, "reconcile_reason": "No rate or no base cost to compare."}

    dar_multiplier, dar_noun = _unit_basis(analysis_unit)
    dsr_multiplier, dsr_noun = _unit_basis(item["unit"])
    if dar_noun != dsr_noun:
        return {
            "reliable": False,
            "reconcile_reason": (
                f"The analysis is priced per {analysis_unit} but the item is priced "
                f"per {item['unit']}."
            ),
        }

    per_schedule_unit = (base / dar_multiplier) * dsr_multiplier
    ratio = per_schedule_unit / rate
    low, high = RECONCILE_BAND
    return {
        "reliable": low <= ratio <= high,
        "base_cost_per_schedule_unit": round(per_schedule_unit, 2),
        "base_to_rate_ratio": round(ratio, 3),
        "reconcile_reason": (
            None if low <= ratio <= high else
            f"Base cost works out to Rs {per_schedule_unit:,.2f} per {item['unit']} "
            f"against a schedule rate of Rs {rate:,.2f}, a ratio of {ratio:.2f}."
        ),
    }


def convert_units(value, from_unit, to_unit):
    """Convert a quantity between units. The model must not apply factors itself."""
    return units.convert(value, from_unit, to_unit)


ANALYSIS_COUNT = None


def usable_analyses():
    """How many rate analyses actually reconcile, per trade.

    The schedule ships thousands of recipes but a quarter of them are filed against
    the wrong code, and those are withheld. Claiming the raw number would promise
    something the app deliberately refuses to show.
    """
    global ANALYSIS_COUNT
    if ANALYSIS_COUNT is None:
        ANALYSIS_COUNT = {}
        for key, t in trades.TRADES.items():
            conn = store.db()
            rows = conn.execute(
                f"""SELECT d.unit AS dar_unit, d.total_base_cost, i.rate, i.unit
                   FROM {t.recipes} d JOIN {t.items} i ON i.code = d.dsr_code
                   WHERE i.rate > 0"""
            ).fetchall()
            conn.close()
            ANALYSIS_COUNT[key] = sum(
                1 for r in rows
                if _reconcile(r["dar_unit"], r["total_base_cost"] or 0.0, r)["reliable"]
            )
    return ANALYSIS_COUNT


SCHEDULE_CODE = re.compile(r"^\d+(\.\d+)*$")


def _chapters_for_trade(key):
    """Sub-heads that price at least one schedule-shaped item."""
    t = trades.get(key)
    conn = store.db()
    rows = conn.execute(
        f"""SELECT s.number, s.name, s.volume,
                   SUM(CASE WHEN i.code GLOB '*.*' THEN 1 ELSE 0 END) AS priced
           FROM {t.sub_heads} s LEFT JOIN {t.items} i ON i.sub_head_id = s.id
           WHERE i.rate > 0 OR i.rate IS NULL
           GROUP BY s.id ORDER BY s.id"""
    ).fetchall()
    conn.close()
    return [
        {"number": r["number"], "name": r["name"],
         "volume": r["volume"], "items": r["priced"]}
        for r in rows
        if SCHEDULE_CODE.match(r["number"]) and r["priced"] > 0
    ]


def list_chapters(trade=None):
    """The real chapters of one or all CPWD schedule books."""
    global CHAPTER_CACHE
    if trade is None:
        if CHAPTER_CACHE is None:
            CHAPTER_CACHE = {key: _chapters_for_trade(key) for key in trades.TRADES}
        return {"chapters": CHAPTER_CACHE}

    if trade not in trades.TRADES:
        known = ", ".join(trades.TRADES)
        return {"error": f"Unknown trade '{trade}'. Known trades: {known}."}

    return {"chapters": {trade: _chapters_for_trade(trade)}}


def _browse_one_chapter(chapter_number, trade, limit):
    """Priced items inside one chapter for a resolved trade."""
    t = trades.get(trade)
    conn = store.db()
    rows = conn.execute(
        f"""SELECT i.code, i.full_description, i.description, i.unit, i.rate
           FROM {t.items} i JOIN {t.sub_heads} s ON s.id = i.sub_head_id
           WHERE s.number = ? AND i.rate > 0
           ORDER BY LENGTH(i.code), i.code LIMIT ?""",
        (str(chapter_number).strip(), int(limit)),
    ).fetchall()
    conn.close()
    bad = retrieval.quarantined() if trade == "civil" else set()
    return {
        "chapter": chapter_number,
        "trade": trade,
        "trade_label": t.label,
        "edition": t.edition,
        "items": [
            {"code": r["code"],
             "description": r["full_description"] or r["description"],
             "unit": r["unit"], "rate": r["rate"]}
            for r in rows if r["code"] not in bad
        ],
    }


def browse_chapter(chapter_number, trade=None, limit=60):
    """Priced items inside one sub-head, for questions that need coverage not ranking."""
    chapter_number = str(chapter_number).strip()

    if trade is not None and trade not in trades.TRADES:
        known = ", ".join(trades.TRADES)
        return {"error": f"Unknown trade '{trade}'. Known trades: {known}."}

    keys = [trade] if trade is not None else list(trades.TRADES)
    present = []
    for key in keys:
        t = trades.get(key)
        conn = store.db()
        found = conn.execute(
            f"SELECT 1 FROM {t.sub_heads} WHERE number = ?", (chapter_number,)
        ).fetchone()
        conn.close()
        if found:
            present.append(key)

    if trade is not None and not present:
        t = trades.get(trade)
        return {"error": f"No chapter {chapter_number} in the {t.label} schedule."}

    if not present:
        return {"error": f"No chapter {chapter_number} in any schedule."}

    if len(present) == 1:
        return _browse_one_chapter(chapter_number, present[0], limit)

    return {
        "chapter": chapter_number,
        "ambiguous": True,
        "error": (
            f"Chapter {chapter_number} exists in more than one CPWD schedule. "
            "Ask which schedule is meant before listing items."
            + _how_to_resolve(present)
        ),
        "candidates": [
            {"trade": k, "trade_label": trades.get(k).label} for k in present
        ],
    }


def check_rate(code, quoted_rate, quoted_unit=None, trade=None):
    """Compare a rate taken from a BOQ against the schedule rate for that code.

    Also compares the unit: a per-cum item measured in sqm is a finding in its own
    right, and one that a rate comparison alone would miss.
    """
    code = code.strip()

    if trade is not None and trade not in trades.TRADES:
        known = ", ".join(trades.TRADES)
        return {"error": f"Unknown trade '{trade}'. Known trades: {known}."}

    resolved = _resolve(code, trade=trade)

    if trade is not None and not resolved:
        t = trades.get(trade)
        return {"error": f"No {t.label} item with code {code}."}

    if not resolved:
        return {"error": f"No DSR item with code {code}."}

    if len(resolved) > 1:
        candidates = [_get_one_item(code, k) for k in resolved]
        return {
            "code": code,
            "ambiguous": True,
            "error": (
                f"Code {code} is priced in more than one CPWD schedule. "
                "Ask which schedule is meant before quoting a rate."
                + _how_to_resolve(resolved)
            ),
            "candidates": candidates,
        }

    t = trades.get(resolved[0])
    conn = store.db()
    row = conn.execute(
        f"SELECT rate, unit, full_description FROM {t.items} WHERE code = ?", (code,)
    ).fetchone()
    conn.close()
    if not row:
        return {"error": f"No {t.label} item with code {code}."}

    schedule = float(row["rate"] or 0.0)
    quoted = float(quoted_rate)
    diff = round(quoted - schedule, 2)
    pct = round(100.0 * diff / schedule, 2) if schedule else None

    out = {
        "code": code,
        "description": row["full_description"],
        "schedule_unit": row["unit"],
        "quoted_rate": quoted,
        "dsr_rate": schedule,
        "difference": diff,
        "percent_variance": pct,
        "matches": abs(diff) < 0.01,
        "source": _cite(code, trade=t.key),
        "trade": t.key,
        "trade_label": t.label,
        "edition": t.edition,
    }
    if quoted_unit:
        out["quoted_unit"] = quoted_unit
        out["unit_matches"] = quoted_unit.strip().lower() == (row["unit"] or "").strip().lower()
    if t.key == "civil" and code in retrieval.quarantined():
        out["warning"] = (
            "The stored rate for this code came from the cement-consumption appendix, "
            "not the rate schedule. Do not treat this comparison as authoritative."
        )
    return out


def compute(expression):
    """Evaluate arithmetic deterministically. The model must not do sums itself."""
    allowed = set("0123456789.+-*/() eE")
    expr = str(expression).strip()
    if not expr or set(expr) - allowed:
        return {"error": "Only numbers and + - * / ( ) are allowed.",
                "expression": expr}
    try:
        value = eval(expr, {"__builtins__": {}}, {})
    except Exception as e:
        return {"error": str(e), "expression": expr}
    return {"expression": expr, "value": round(float(value), 4)}


SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "search_dsr",
            "description": (
                "Search the CPWD DSR schedule books in plain English or by keyword. "
                "Use this first for any question about what an item is or what it costs. "
                "Supports three books: civil (CPWD DSR 2023 Civil), enm (CPWD DSR 2025 "
                "Electrical and Mechanical), and hort (CPWD DSR 2025 Horticulture and "
                "Landscaping). Pass trade to narrow the search to one book. "
                "Chapter 1 carriage entries are excluded from civil unless "
                "include_carriage is true."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Plain-English description of the work"},
                    "trade": {"type": "string", "description": "Optional: civil, enm, or hort"},
                    "limit": {"type": "integer", "description": "Results to return, default 8"},
                    "include_carriage": {"type": "boolean", "description": "Include material freight rates"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_item",
            "description": (
                "Full schedule entry for one exact DSR code, with its child items and "
                "source page. Use after search to confirm the precise sub-item, and "
                "whenever the user names a code."
            ),
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string", "description": "e.g. 6.26.1"}},
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_rate_analysis",
            "description": (
                "The DAR rate analysis behind an item: every labour, material and "
                "carriage input with quantity and amount. Use when asked why a rate is "
                "what it is, what goes into an item, or to build a non-scheduled item."
            ),
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string"}},
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_chapters",
            "description": "List the 29 sub-heads of the civil schedule with item counts.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browse_chapter",
            "description": (
                "List priced items in one sub-head, e.g. '13.0'. Use when the user wants "
                "coverage of a category rather than the single best match."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "chapter_number": {"type": "string", "description": "e.g. 13.0"},
                    "limit": {"type": "integer"},
                },
                "required": ["chapter_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_rate",
            "description": (
                "Check a rate taken from a BOQ against the DSR schedule rate for that "
                "code. Returns the schedule rate, the variance in rupees and percent, "
                "and whether the unit matches. Use whenever the user gives a rate to check."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "quoted_rate": {"type": "number", "description": "Rate as it appears in the BOQ"},
                    "quoted_unit": {"type": "string", "description": "Unit as it appears in the BOQ"},
                },
                "required": ["code", "quoted_rate"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compute",
            "description": (
                "Evaluate an arithmetic expression. You must use this for every "
                "multiplication, total or percentage rather than calculating yourself."
            ),
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "e.g. 347.05*128.5"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "convert_units",
            "description": (
                "Convert a quantity between units of length, area or volume: feet to "
                "metres, sqft to sqm, cuft to cum, inches to mm. Use this for every "
                "conversion. Never apply a conversion factor from memory."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "value": {"type": "number"},
                    "from_unit": {"type": "string", "description": "e.g. ft, inch, sqft, cuft"},
                    "to_unit": {"type": "string", "description": "e.g. m, mm, sqm, cum"},
                },
                "required": ["value", "from_unit", "to_unit"],
            },
        },
    },
]

REGISTRY = {
    "search_dsr": search_dsr,
    "get_item": get_item,
    "get_rate_analysis": get_rate_analysis,
    "list_chapters": list_chapters,
    "browse_chapter": browse_chapter,
    "check_rate": check_rate,
    "compute": compute,
    "convert_units": convert_units,
}


def dispatch(name, arguments):
    """Run a tool by name. Errors are returned to the model, not raised."""
    fn = REGISTRY.get(name)
    if not fn:
        return {"error": f"Unknown tool {name}."}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except json.JSONDecodeError as e:
            return {"error": f"Arguments were not valid JSON: {e}"}
    try:
        return fn(**arguments)
    except TypeError as e:
        return {"error": f"Bad arguments for {name}: {e}"}
    except Exception as e:
        return {"error": f"{name} failed: {e}"}


def cited_codes(result):
    """Codes in a tool result that have a source page, with their trade."""
    citations = []
    if not isinstance(result, dict):
        return citations
    source = result.get("source") or {}
    if source.get("trade") and result.get("code"):
        citations.append({"code": result["code"], "trade": source["trade"]})
    for item in result.get("items", []) or []:
        item_source = item.get("source") or {}
        if item_source.get("trade") and item.get("code"):
            citations.append({"code": item["code"], "trade": item_source["trade"]})
    return citations
