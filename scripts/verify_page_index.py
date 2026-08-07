"""Check that each indexed rectangle actually contains its item's code and rate.

A page number alone is not a citation. This clips the text inside the stored
rectangle and asserts the code and the rate both fall inside it.
"""

import os
import random
import sqlite3
import sys

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import trades  # noqa: E402

DSR_ROOT = os.path.abspath(os.path.join(ROOT, "..", "dsr"))
SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
IDX_DB = os.path.join(ROOT, "data", "page_index.db")
VOLUMES = {
    1: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_1_Civil.pdf"),
    2: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_2_Civil.pdf"),
}

SAMPLE = 400

src = sqlite3.connect(SRC_DB)
idx = sqlite3.connect(IDX_DB)

rows = idx.execute(
    "SELECT code, volume, page, x0, y0, x1, y1, method FROM item_pages WHERE trade = ?",
    (trades.DEFAULT,),
).fetchall()
rates = dict(src.execute("SELECT code, rate FROM dsr_items WHERE rate > 0"))

priced = [r for r in rows if r[0] in rates]
random.seed(7)
sample = random.sample(priced, min(SAMPLE, len(priced)))

docs = {v: fitz.open(p) for v, p in VOLUMES.items()}

code_ok = rate_ok = both = 0
failures = []
for code, vol, page, x0, y0, x1, y1, method in sample:
    clip = fitz.Rect(x0, y0, x1, y1)
    text = docs[vol][page].get_text(clip=clip)
    c_in = code in text
    r_in = f"{rates[code]:.2f}" in text
    code_ok += c_in
    rate_ok += r_in
    if c_in and r_in:
        both += 1
    else:
        failures.append((code, vol, page, method, c_in, r_in))

n = len(sample)
print(f"sampled {n} priced items")
print(f"  code inside rect : {code_ok} ({100*code_ok/n:.1f} percent)")
print(f"  rate inside rect : {rate_ok} ({100*rate_ok/n:.1f} percent)")
print(f"  both             : {both} ({100*both/n:.1f} percent)")

by_method = {}
for f in failures:
    by_method[f[3]] = by_method.get(f[3], 0) + 1
print(f"\nfailures by method: {by_method}")
print("first failures (code, vol, page, method, code_in, rate_in):")
for f in failures[:12]:
    print("  ", f)

for d in docs.values():
    d.close()
