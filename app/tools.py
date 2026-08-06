"""The agent's tools.

Division of labour, and the reason this file exists: the model chooses what to look
up and how to explain it, but never supplies a number. Every rate here is read from
the schedule and every total is computed in Python. A tool result is the only place
a rupee figure may come from.
"""

import json

from . import config, retrieval, store

CHAPTER_CACHE = None


def _cite(code):
    """Attach the source page so any quoted rate can be opened in the PDF."""
    page = store.page_for(code)
    if not page:
        return None
    return {"volume": page["volume"], "page": page["page"]}


def search_dsr(query, limit=8, include_carriage=False):
    """Hybrid search over the schedule."""
    hits = retrieval.search(query, limit=int(limit), include_carriage=include_carriage)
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
                "source": _cite(h["code"]),
            }
            for h in hits
        ],
    }


def get_item(code):
    """Everything the schedule holds for one code, including its children."""
    code = code.strip()
    conn = store.db()
    row = conn.execute(
        """SELECT i.code, i.description, i.full_description, i.unit, i.rate,
                  i.parent_code, i.parent_description, s.name AS chapter, s.number AS chapter_no
           FROM dsr_items i LEFT JOIN sub_heads s ON s.id = i.sub_head_id
           WHERE i.code = ?""",
        (code,),
    ).fetchone()
    if not row:
        conn.close()
        return {"error": f"No DSR item with code {code}."}

    children = conn.execute(
        """SELECT code, description, unit, rate FROM dsr_items
           WHERE parent_code = ? ORDER BY LENGTH(code), code LIMIT 40""",
        (code,),
    ).fetchall()
    has_recipe = conn.execute(
        "SELECT 1 FROM dar_recipes WHERE dsr_code = ?", (code,)
    ).fetchone() is not None
    conn.close()

    quarantine = retrieval.quarantined()
    out = {
        "code": row["code"],
        "description": row["full_description"] or row["description"],
        "unit": row["unit"],
        "rate": row["rate"],
        "chapter": f"{row['chapter_no']} {row['chapter']}" if row["chapter"] else None,
        "parent_code": row["parent_code"],
        "is_header_row": (row["rate"] or 0) == 0,
        "has_rate_analysis": has_recipe,
        "source": _cite(code),
        "children": [
            {"code": c["code"], "description": c["description"],
             "unit": c["unit"], "rate": c["rate"]}
            for c in children
        ],
    }
    if code in quarantine:
        out["warning"] = (
            "This row's stored rate came from the cement-consumption appendix, not "
            "the rate schedule. Do not quote it."
        )
    return out


def get_rate_analysis(code):
    """The DAR recipe: every labour, material and carriage input behind a rate."""
    code = code.strip()
    conn = store.db()
    recipe = conn.execute(
        "SELECT unit, total_base_cost FROM dar_recipes WHERE dsr_code = ?", (code,)
    ).fetchone()
    if not recipe:
        conn.close()
        return {
            "code": code,
            "error": "No DAR rate analysis published for this code.",
            "note": "2,800 of 4,192 civil items have one. Non-scheduled items never do.",
        }

    rows = conn.execute(
        """SELECT component_type, basic_rate_code, description, quantity, unit, amount
           FROM dar_ingredients WHERE dsr_code = ?
           ORDER BY component_type, basic_rate_code""",
        (code,),
    ).fetchall()
    item = conn.execute(
        "SELECT rate, unit FROM dsr_items WHERE code = ?", (code,)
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

    return {
        "code": code,
        "analysis_unit": recipe["unit"],
        "ingredients": ingredients,
        "ingredient_total": computed,
        "published_base_cost": base,
        "reconciles": abs(computed - base) <= max(1.0, 0.01 * base),
        "schedule_rate": item["rate"] if item else None,
        "schedule_unit": item["unit"] if item else None,
        "note": "Base cost is the sum of inputs, before the CPWD loadings that "
                "produce the published schedule rate.",
        "source": _cite(code),
    }


def list_chapters():
    """The 29 sub-heads of the civil schedule."""
    global CHAPTER_CACHE
    if CHAPTER_CACHE is None:
        conn = store.db()
        rows = conn.execute(
            """SELECT s.number, s.name, s.volume, COUNT(i.id) AS n
               FROM sub_heads s LEFT JOIN dsr_items i ON i.sub_head_id = s.id
               GROUP BY s.id ORDER BY s.id"""
        ).fetchall()
        conn.close()
        CHAPTER_CACHE = [
            {"number": r["number"], "name": r["name"],
             "volume": r["volume"], "items": r["n"]}
            for r in rows
        ]
    return {"chapters": CHAPTER_CACHE}


def browse_chapter(chapter_number, limit=60):
    """Priced items inside one sub-head, for questions that need coverage not ranking."""
    conn = store.db()
    rows = conn.execute(
        """SELECT i.code, i.full_description, i.description, i.unit, i.rate
           FROM dsr_items i JOIN sub_heads s ON s.id = i.sub_head_id
           WHERE s.number = ? AND i.rate > 0
           ORDER BY LENGTH(i.code), i.code LIMIT ?""",
        (str(chapter_number).strip(), int(limit)),
    ).fetchall()
    conn.close()
    bad = retrieval.quarantined()
    return {
        "chapter": chapter_number,
        "items": [
            {"code": r["code"],
             "description": r["full_description"] or r["description"],
             "unit": r["unit"], "rate": r["rate"]}
            for r in rows if r["code"] not in bad
        ],
    }


def check_rate(code, quoted_rate, quoted_unit=None):
    """Compare a rate taken from a BOQ against the schedule rate for that code.

    Also compares the unit: a per-cum item measured in sqm is a finding in its own
    right, and one that a rate comparison alone would miss.
    """
    conn = store.db()
    row = conn.execute(
        "SELECT rate, unit, full_description FROM dsr_items WHERE code = ?", (code.strip(),)
    ).fetchone()
    conn.close()
    if not row:
        return {"error": f"No DSR item with code {code}."}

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
        "source": _cite(code),
    }
    if quoted_unit:
        out["quoted_unit"] = quoted_unit
        out["unit_matches"] = quoted_unit.strip().lower() == (row["unit"] or "").strip().lower()
    if code in retrieval.quarantined():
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
                "Search the CPWD DSR 2023 civil schedule in plain English or by keyword. "
                "Use this first for any question about what an item is or what it costs. "
                "Chapter 1 carriage entries are excluded unless include_carriage is true."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Plain-English description of the work"},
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
                "Audit a rate taken from a BOQ against the DSR schedule rate for that "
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
]

REGISTRY = {
    "search_dsr": search_dsr,
    "get_item": get_item,
    "get_rate_analysis": get_rate_analysis,
    "list_chapters": list_chapters,
    "browse_chapter": browse_chapter,
    "check_rate": check_rate,
    "compute": compute,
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
    """Codes in a tool result that have a source page, for the PDF pane."""
    codes = []
    if not isinstance(result, dict):
        return codes
    if result.get("source") and result.get("code"):
        codes.append(result["code"])
    for item in result.get("items", []) or []:
        if item.get("source"):
            codes.append(item["code"])
    return codes
