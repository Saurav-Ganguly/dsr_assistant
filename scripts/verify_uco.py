"""Pull exact descriptions for codes under review, and re-search the lines that failed."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import tools  # noqa: E402

CODES = ["9.166.1", "9.169", "9.157.1", "9.168", "9.155", "9.121",
         "26.27.1", "12.52.1", "12.52.4", "13.83.2", "13.48A.1",
         "21.18", "9.6.3", "9.124.1", "11.46.2", "15.57", "15.39.2"]

RESEARCH = [
    ("disposal of malba by mechanical transport per cum", "civil"),
    ("carriage of building rubbish lead 5 km", "civil"),
    ("toughened glass partition screen fixing", "civil"),
    ("aluminium glazed door shutter", "civil"),
    ("mineral fibre tile false ceiling", "civil"),
    ("venetian blind roller blind window", "civil"),
    ("granite stone kitchen platform counter top", "civil"),
    ("full height partition with laminate both sides", "civil"),
]

print("=" * 30, "EXACT ITEMS UNDER REVIEW", "=" * 30)
for c in CODES:
    try:
        r = tools.get_item(c, trade="civil")
        it = (r.get("items") or [r])[0] if isinstance(r, dict) else r
        d = it.get("full_description") or it.get("description") or ""
        print(f"\n[{c}] unit={it.get('unit')}  rate={it.get('rate')}  page={it.get('page')}")
        print("   ", " ".join(d.split())[:400])
    except Exception as e:
        print(f"\n[{c}] ERROR {e}")

print("\n" + "=" * 30, "RE-SEARCH FOR FAILED LINES", "=" * 30)
for q, tr in RESEARCH:
    r = tools.search_dsr(q, trade=tr, limit=5)
    print(f"\n>> {q}")
    for it in r.get("items", []):
        d = " ".join((it.get("description") or "").split())[:150]
        print(f"   {it.get('code'):<12} {str(it.get('unit')):<8} {str(it.get('rate')):>10}  {d}")
