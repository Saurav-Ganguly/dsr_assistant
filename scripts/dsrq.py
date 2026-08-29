"""Small CLI over the DSR agent's tool layer, so another agent can query the schedules.

  uv run python scripts/dsrq.py search "<query>" [civil|enm|hort] [limit]
  uv run python scripts/dsrq.py item <code> [civil|enm|hort]
  uv run python scripts/dsrq.py analysis <code> [civil|enm|hort]
  uv run python scripts/dsrq.py checkrate <code> <rate> [unit] [trade]

Output is plain text, one item per block, with the code, unit, printed rate and page.
Rates are printed exactly as they appear in the schedule. Never retype one by hand.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import tools  # noqa: E402


def show(it, width=600):
    d = " ".join((it.get("full_description") or it.get("description") or "").split())
    print(f"CODE {it.get('code')} | UNIT {it.get('unit')} | RATE {it.get('rate')} "
          f"| PAGE {it.get('page') or it.get('page_number')} | VOL {it.get('volume')}")
    print(f"   {d[:width]}")


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return
    cmd = sys.argv[1]

    if cmd == "search":
        q = sys.argv[2]
        trade = sys.argv[3] if len(sys.argv) > 3 else None
        limit = int(sys.argv[4]) if len(sys.argv) > 4 else 8
        r = tools.search_dsr(q, trade=trade, limit=limit)
        print(f"QUERY {q!r} trade={trade} -> {r.get('count')} hits")
        for it in r.get("items", []):
            show(it, 320)

    elif cmd == "item":
        trade = sys.argv[3] if len(sys.argv) > 3 else None
        r = tools.get_item(sys.argv[2], trade=trade)
        for it in (r.get("items") or []):
            show(it, 1500)
        if not r.get("items"):
            print(r)

    elif cmd == "analysis":
        trade = sys.argv[3] if len(sys.argv) > 3 else None
        r = tools.get_rate_analysis(sys.argv[2], trade=trade)
        print(r)

    elif cmd == "checkrate":
        code, rate = sys.argv[2], float(sys.argv[3])
        unit = sys.argv[4] if len(sys.argv) > 4 else None
        trade = sys.argv[5] if len(sys.argv) > 5 else None
        print(tools.check_rate(code, rate, quoted_unit=unit, trade=trade))

    else:
        print(__doc__)


if __name__ == "__main__":
    main()
