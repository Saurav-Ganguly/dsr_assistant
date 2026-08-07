"""Locate every DSR item in the source PDFs and record its page and row rectangle.

The dsr_items.page_number column in the source database is entirely NULL, so the
page a rate came from cannot be cited today. This scans both civil volumes, finds
each item code in the left-hand code column, and resolves ambiguity by checking
whether the item's rate appears on the same page - the cement-consumption appendix
repeats every code but never repeats the rate.

Output: data/page_index.db with one row per item (trade, code, volume, page, rect).
"""

import os
import re
import sqlite3
import sys

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import trades  # noqa: E402

DSR_ROOT = os.path.abspath(os.path.join(ROOT, "..", "dsr"))
SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
OUT_DB = os.path.join(ROOT, "data", "page_index.db")

CODE_RE = re.compile(r"^\d+(\.\d+)+[A-Za-z]?$")

BOOKS = {
    "civil": {
        "table": "dsr_items",
        "volumes": {
            1: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_1_Civil.pdf"),
            2: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_2_Civil.pdf"),
        },
        "band": (55.0, 200.0),
    },
}


def scan_volume(pdf_path, band):
    """Return (column_hits, anywhere_hits) as {code: [(page, rect, text, page_rect)]}.

    Chapter 1 (carriage) is laid out as a matrix, so its codes sit mid-page rather
    than in the code column. The anywhere map is the fallback for those.
    """
    col_min, col_max = band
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
            (w for w in codes if col_min <= w[0] <= col_max), key=lambda w: w[1]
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


def load_items(src_db, table):
    """Return rows of (code, volume, rate) for a source item table."""
    src = sqlite3.connect(src_db)
    items = src.execute(
        f"SELECT code, volume, rate FROM {table} WHERE code IS NOT NULL"  # noqa: S608
    ).fetchall()
    src.close()
    return items


def build_trade_index(out, trade_key, book):
    """Scan one trade's volumes and write its item_pages rows."""
    trade = trades.get(trade_key)
    items = load_items(SRC_DB, book["table"])
    band = book["band"]

    col_map, any_map = {}, {}
    for vol, path in book["volumes"].items():
        print(f"scanning volume {vol}: {os.path.basename(path)}")
        col_map[vol], any_map[vol] = scan_volume(path, band)
        print(f"  codes in code-column: {len(col_map[vol])}, anywhere: {len(any_map[vol])}")

    def lookup(maps, code, vol):
        """Try the item's own volume first, then the other one."""
        for v in (vol, 2 if vol == 1 else 1):
            c = maps.get(v, {}).get(code)
            if c:
                return c, v
        return None, vol

    out.execute("DELETE FROM item_pages WHERE trade = ?", (trade.key,))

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
            "INSERT OR REPLACE INTO item_pages "
            "(trade, code, volume, page, x0, y0, x1, y1, page_width, page_height, ambiguous, method) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (trade.key, code, v, pno, rect[0], rect[1], rect[2], rect[3],
             prect.x1, prect.y1, 1 if len(cands) > 1 else 0, method),
        )
        by_method[method] = by_method.get(method, 0) + 1
        hit += 1

    out.commit()
    amb = out.execute(
        "SELECT COUNT(*) FROM item_pages WHERE trade = ? AND ambiguous=1", (trade.key,)
    ).fetchone()[0]

    print(f"\nlocated {hit} of {len(items)} items ({100*hit/len(items):.1f} percent)")
    print(f"  by method: {by_method}")
    print(f"unlocated: {miss}, multi-candidate: {amb}")


def ensure_schema(out):
    """Create item_pages with trade in the primary key if it does not exist.

    If an older single-key table exists, migrate its rows into the new schema
    under the default trade so existing civil data is preserved.
    """
    has_table = out.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_pages'"
    ).fetchone()
    if has_table:
        has_trade = out.execute(
            "SELECT 1 FROM pragma_table_info('item_pages') WHERE name='trade'"
        ).fetchone()
        if not has_trade:
            out.execute("ALTER TABLE item_pages RENAME TO item_pages_old")
            out.execute("""
                CREATE TABLE item_pages (
                    trade TEXT NOT NULL,
                    code TEXT NOT NULL,
                    volume INTEGER,
                    page INTEGER,
                    x0 REAL, y0 REAL, x1 REAL, y1 REAL,
                    page_width REAL, page_height REAL,
                    ambiguous INTEGER,
                    method TEXT,
                    PRIMARY KEY (trade, code)
                )
            """)
            out.execute("""
                INSERT INTO item_pages
                    (trade, code, volume, page,
                     x0, y0, x1, y1, page_width, page_height,
                     ambiguous, method)
                SELECT ?, code, volume, page,
                       x0, y0, x1, y1, page_width, page_height,
                       ambiguous, method
                FROM item_pages_old
            """, (trades.DEFAULT,))
            out.execute("DROP TABLE item_pages_old")
            return

    out.execute("""
        CREATE TABLE IF NOT EXISTS item_pages (
            trade TEXT NOT NULL,
            code TEXT NOT NULL,
            volume INTEGER,
            page INTEGER,
            x0 REAL, y0 REAL, x1 REAL, y1 REAL,
            page_width REAL, page_height REAL,
            ambiguous INTEGER,
            method TEXT,
            PRIMARY KEY (trade, code)
        )
    """)


def main(trade_keys=None):
    if not os.path.exists(SRC_DB):
        sys.exit(f"source db not found: {SRC_DB}")
    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)

    if not trade_keys:
        trade_keys = list(BOOKS.keys())

    out = sqlite3.connect(OUT_DB)
    ensure_schema(out)

    for key in trade_keys:
        book = BOOKS.get(key)
        if book is None:
            sys.exit(f"unknown trade: {key}")
        print(f"building index for trade: {key}")
        build_trade_index(out, key, book)

    out.close()


if __name__ == "__main__":
    main(sys.argv[1:])
