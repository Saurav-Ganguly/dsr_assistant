"""Locate every DSR item in the source PDFs and record its page and row rectangle.

The dsr_items.page_number column in the source database is entirely NULL, so the
page a rate came from cannot be cited today. This scans both civil volumes, finds
each item code in the left-hand code column, and resolves ambiguity by checking
whether the item's rate appears on the same page - the cement-consumption appendix
repeats every code but never repeats the rate.

Output: data/page_index.db with one row per item (code, volume, page, rect).
"""

import os
import re
import sqlite3
import sys

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSR_ROOT = os.path.abspath(os.path.join(ROOT, "..", "dsr"))
SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
OUT_DB = os.path.join(ROOT, "data", "page_index.db")

VOLUMES = {
    1: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_1_Civil.pdf"),
    2: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_2_Civil.pdf"),
}

CODE_RE = re.compile(r"^\d+(\.\d+)+[A-Za-z]?$")
# The code column starts at x0 ~107; each extra nesting level indents about 50pt,
# so a four-level code such as 18.31.5.1 sits near 167. Band must cover both.
COL_MIN, COL_MAX = 55.0, 200.0


def scan_volume(pdf_path):
    """Return (column_hits, anywhere_hits) as {code: [(page, rect, text, page_rect)]}.

    Chapter 1 (carriage) is laid out as a matrix, so its codes sit mid-page rather
    than in the code column. The anywhere map is the fallback for those.
    """
    doc = fitz.open(pdf_path)
    column, anywhere = {}, {}
    for pno in range(doc.page_count):
        page = doc[pno]
        words = page.get_text("words")
        codes = [w for w in words if CODE_RE.match(w[4])]
        if not codes:
            continue
        text = page.get_text()
        # Fallback rows (matrix layouts such as chapter 1 carriage) still get a
        # band across to the right margin so the rate is inside the highlight.
        by_row = sorted(codes, key=lambda w: (round(w[1]), w[0]))
        for i, w in enumerate(by_row):
            nxt = next((c[1] for c in by_row[i + 1:] if c[1] > w[3]), None)
            bottom = min(nxt - 1, w[3] + 60) if nxt else w[3] + 12
            rect = (w[0] - 3, w[1] - 2, page.rect.x1 - 40, max(bottom, w[3] + 2))
            anywhere.setdefault(w[4], []).append((pno, rect, text, page.rect))

        in_col = sorted(
            (w for w in codes if COL_MIN <= w[0] <= COL_MAX), key=lambda w: w[1]
        )
        for i, w in enumerate(in_col):
            # Row extends from this code down to the next code on the page.
            bottom = in_col[i + 1][1] - 1 if i + 1 < len(in_col) else page.rect.y1 - 40
            if bottom <= w[1]:
                bottom = w[3]
            rect = (w[0] - 4, w[1] - 2, page.rect.x1 - 40, bottom)
            column.setdefault(w[4], []).append((pno, rect, text, page.rect))
    doc.close()
    return column, anywhere


def pick_page(candidates, rate):
    """Choose the schedule page over the appendix by looking for the rate."""
    if len(candidates) == 1:
        return candidates[0]
    rate_str = f"{rate:.2f}" if rate else None
    scored = []
    for c in candidates:
        pno, rect, text, prect = c
        score = 0
        if rate_str and rate_str in text:
            score += 10
        if "COEFFICIENTS FOR CEMENT" in text:
            score -= 8
        if "SUB HEAD" in text:
            score += 2
        scored.append((score, -pno, c))
    scored.sort(reverse=True)
    return scored[0][2]


def main():
    if not os.path.exists(SRC_DB):
        sys.exit(f"source db not found: {SRC_DB}")
    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)

    src = sqlite3.connect(SRC_DB)
    items = src.execute(
        "SELECT code, volume, rate FROM dsr_items WHERE code IS NOT NULL"
    ).fetchall()
    src.close()

    col_map, any_map = {}, {}
    for vol, path in VOLUMES.items():
        print(f"scanning volume {vol}: {os.path.basename(path)}")
        col_map[vol], any_map[vol] = scan_volume(path)
        print(f"  codes in code-column: {len(col_map[vol])}, anywhere: {len(any_map[vol])}")

    out = sqlite3.connect(OUT_DB)
    out.execute("DROP TABLE IF EXISTS item_pages")
    out.execute("""
        CREATE TABLE item_pages (
            code TEXT PRIMARY KEY,
            volume INTEGER,
            page INTEGER,
            x0 REAL, y0 REAL, x1 REAL, y1 REAL,
            page_width REAL, page_height REAL,
            ambiguous INTEGER,
            method TEXT
        )
    """)

    def lookup(maps, code, vol):
        """Try the item's own volume first, then the other one."""
        for v in (vol, 2 if vol == 1 else 1):
            c = maps.get(v, {}).get(code)
            if c:
                return c, v
        return None, vol

    hit = miss = 0
    by_method = {}
    for code, vol, rate in items:
        cands, v = lookup(col_map, code, vol)
        method = "column"
        if not cands:
            cands, v = lookup(any_map, code, vol)
            method = "anywhere"
        if not cands:
            miss += 1
            continue
        pno, rect, _, prect = pick_page(cands, rate)
        out.execute(
            "INSERT OR REPLACE INTO item_pages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (code, v, pno, rect[0], rect[1], rect[2], rect[3],
             prect.x1, prect.y1, 1 if len(cands) > 1 else 0, method),
        )
        by_method[method] = by_method.get(method, 0) + 1
        hit += 1

    out.commit()
    amb = out.execute("SELECT COUNT(*) FROM item_pages WHERE ambiguous=1").fetchone()[0]
    out.close()

    print(f"\nlocated {hit} of {len(items)} items ({100*hit/len(items):.1f} percent)")
    print(f"  by method: {by_method}")
    print(f"unlocated: {miss}, multi-candidate: {amb}")


if __name__ == "__main__":
    main()
