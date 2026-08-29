"""Harvest DSR candidates for the UCO Kirti Nagar BOQ through the agent's own tool layer.

Run:  uv run python scripts/harvest_uco.py <trade> <out.json>
where <trade> is 'civil' or 'enm'.

Every candidate carries the code, unit, printed rate and source page exactly as the
agent returns them, so a rate that cannot be traced never reaches the workbook.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import tools  # noqa: E402

SPEC = r"c:\Users\Hp\Desktop\rate analysis\boq_items.json"


def slim(item):
    """Keep what the workbook needs; drop the 2 kB specification prose."""
    desc = item.get("full_description") or item.get("description") or ""
    return {
        "code": item.get("code"),
        "unit": item.get("unit"),
        "rate": item.get("rate"),
        "page": item.get("page") or item.get("page_number"),
        "volume": item.get("volume"),
        "schedule": item.get("schedule") or item.get("trade"),
        "description_short": desc[:300],
        "description_full": desc,
    }


def main():
    trade = sys.argv[1]
    out_path = sys.argv[2]

    spec = json.load(open(SPEC, encoding="utf-8"))
    wanted = [i for i in spec["items"] if i["trade"] == trade and i.get("search")]
    print(f"{trade}: {len(wanted)} items to search", flush=True)

    results = []
    for it in wanted:
        try:
            r = tools.search_dsr(it["search"], trade=trade, limit=6)
            cands = [slim(x) for x in r.get("items", [])]
        except Exception as exc:  # a failed lookup must be visible, not silently empty
            cands = []
            print(f"  !! sn={it['sn']} {exc}", flush=True)
        results.append({
            "sn": it["sn"],
            "section": it["section"],
            "boq_description": it["description"],
            "boq_unit": it["unit"],
            "search": it["search"],
            "candidates": cands,
        })
        top = cands[0]["code"] if cands else "-"
        print(f"  sn={it['sn']:>3}  {it['search'][:44]:<46} -> {len(cands)} cands, top {top}", flush=True)

    json.dump(results, open(out_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("wrote", out_path, flush=True)


if __name__ == "__main__":
    main()
