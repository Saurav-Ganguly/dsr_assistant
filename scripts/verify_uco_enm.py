"""Second pass over the E&M lines that came back null or weak."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import tools  # noqa: E402

QUERIES = [
    ("sn47 16A power point", "power plug point board group"),
    ("sn50 distribution board", "distribution board TPN SPN MCB way prewired"),
    ("sn51 earthing", "earthing with GI plate electrode earth pit"),
    ("sn51 earthing b", "copper plate earthing station"),
    ("sn52 LED panel", "LED panel light recessed mounting ceiling luminaire"),
    ("sn52 LED panel b", "supplying and fixing LED light fitting complete"),
    ("sn55 LED strip", "LED flexible strip light rope"),
    ("sn56 wall fan", "fan wall mounted sweep"),
    ("sn56 wall fan b", "ceiling fan sweep mm supplying installing"),
    ("sn57 exhaust fan", "exhaust fan supplying and fixing sweep"),
]

for label, q in QUERIES:
    r = tools.search_dsr(q, trade="enm", limit=6)
    print(f"\n>> {label}  |  {q}")
    for it in r.get("items", []):
        d = " ".join((it.get("description") or "").split())[:130]
        print(f"   {str(it.get('code')):<12} {str(it.get('unit')):<7} {str(it.get('rate')):>9}  {d}")
