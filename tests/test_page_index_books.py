"""Verify the page index builder locates E&M and horticulture items correctly."""

import os
import sqlite3

import fitz
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys_path = os.path.join(ROOT, "scripts")
if sys_path not in os.sys.path:
    os.sys.path.insert(0, sys_path)

from build_page_index import BOOKS, CODE_RE  # noqa: E402

PAGE_DB = os.path.join(ROOT, "data", "page_index.db")


@pytest.fixture
def page_db():
    if not os.path.exists(PAGE_DB):
        pytest.skip(f"page index missing: {PAGE_DB}")
    conn = sqlite3.connect(PAGE_DB)
    conn.row_factory = sqlite3.Row
    return conn


def has_trade_rows(db, trade):
    row = db.execute(
        "SELECT COUNT(*) FROM item_pages WHERE trade = ?", (trade,)
    ).fetchone()
    return row[0] > 0 if row else False


def require_trade(db, trade):
    if not has_trade_rows(db, trade):
        pytest.skip(f"no rows in page_index.db for trade {trade}")


SRC_DB = os.path.join(os.path.dirname(ROOT), "dsr", "data", "dsr_civil.db")


def count_priced_addressable(table):
    src = sqlite3.connect(SRC_DB)
    src.row_factory = sqlite3.Row
    try:
        rows = src.execute(
            f"SELECT code, rate FROM {table} WHERE code IS NOT NULL AND rate > 0",  # noqa: S608
        ).fetchall()
    finally:
        src.close()
    return [r for r in rows if CODE_RE.match(r["code"])]


def test_civil_rows_exist(page_db):
    require_trade(page_db, "civil")
    count = page_db.execute(
        "SELECT COUNT(*) FROM item_pages WHERE trade = 'civil'"
    ).fetchone()[0]
    assert count == 3897


def test_enm_rows_meet_gate(page_db):
    require_trade(page_db, "enm")
    priced = count_priced_addressable("dsr_enm_items")
    total = len(priced)
    indexed = page_db.execute(
        "SELECT COUNT(*) FROM item_pages WHERE trade = 'enm'"
    ).fetchone()[0]
    assert indexed >= 2100
    assert indexed >= total * 0.95


def test_hort_rows_meet_gate(page_db):
    require_trade(page_db, "hort")
    priced = count_priced_addressable("dsr_hort_items")
    total = len(priced)
    indexed = page_db.execute(
        "SELECT COUNT(*) FROM item_pages WHERE trade = 'hort'"
    ).fetchone()[0]
    assert indexed >= 785
    assert indexed >= total * 0.95


def test_enm_code_one_five_is_page_twelve(page_db):
    require_trade(page_db, "enm")
    row = page_db.execute(
        "SELECT page, rate_verified FROM item_pages WHERE trade = 'enm' AND code = '1.5'"
    ).fetchone()
    assert row is not None, "expected enm code 1.5 to be indexed"
    assert row["page"] == 12, f"expected code 1.5 on page 12, got page {row['page']}"


def test_shared_code_across_trades_has_distinct_pages(page_db):
    require_trade(page_db, "civil")
    require_trade(page_db, "enm")
    civil_rows = page_db.execute(
        "SELECT code, page FROM item_pages WHERE trade = 'civil'"
    ).fetchall()
    enm_rows = page_db.execute(
        "SELECT code, page FROM item_pages WHERE trade = 'enm'"
    ).fetchall()
    civil_pages = {r["code"]: r["page"] for r in civil_rows}
    enm_pages = {r["code"]: r["page"] for r in enm_rows}
    shared = set(civil_pages) & set(enm_pages)
    assert shared, "expected at least one code present in both civil and enm"
    for code in shared:
        if civil_pages[code] != enm_pages[code]:
            return
    pytest.fail("no shared civil/enm code has a different page")


def test_hort_rows_point_at_schedule_banner(page_db):
    require_trade(page_db, "hort")
    rows = page_db.execute(
        "SELECT code, page, volume FROM item_pages WHERE trade = 'hort'"
    ).fetchall()
    assert len(rows) >= 30, "need at least 30 hort rows to sample"
    path = BOOKS["hort"]["volumes"][1]
    doc = fitz.open(path)
    try:
        sampled = 0
        for row in rows:
            page = doc[row["page"]]
            text = page.get_text()
            assert "DELHI SCHEDULE OF RATES" in text, (
                f"hort code {row['code']} on page {row['page']} lacks schedule banner"
            )
            sampled += 1
            if sampled >= 30:
                break
    finally:
        doc.close()


def test_hort_rows_never_point_at_analysis_only(page_db):
    require_trade(page_db, "hort")
    rows = page_db.execute(
        "SELECT code, page FROM item_pages WHERE trade = 'hort'"
    ).fetchall()
    path = BOOKS["hort"]["volumes"][1]
    doc = fitz.open(path)
    try:
        for row in rows:
            page = doc[row["page"]]
            text = page.get_text()
            assert "DELHI SCHEDULE OF RATES" in text or "ANALYSIS OF RATES" not in text, (
                f"hort code {row['code']} on page {row['page']} is analysis-only"
            )
    finally:
        doc.close()


def test_rate_verified_gates(page_db):
    for trade, gate in [("civil", 3700), ("enm", 2100), ("hort", 800)]:
        require_trade(page_db, trade)
        verified = page_db.execute(
            "SELECT COUNT(*) FROM item_pages WHERE trade = ? AND rate_verified = 1",
            (trade,),
        ).fetchone()[0]
        assert verified >= gate, f"expected {trade} rate_verified >= {gate}, got {verified}"


def test_some_rows_are_not_rate_verified(page_db):
    any_unverified = False
    for trade in ("civil", "enm", "hort"):
        if not has_trade_rows(page_db, trade):
            continue
        row = page_db.execute(
            "SELECT code, volume, page, x0, y0, x1, y1 FROM item_pages "
            "WHERE trade = ? AND rate_verified = 0 LIMIT 1",
            (trade,),
        ).fetchone()
        if row is not None:
            any_unverified = True
            assert row["volume"] is not None
            assert row["page"] is not None
            assert row["x0"] is not None and row["y0"] is not None
            assert row["x1"] is not None and row["y1"] is not None
    assert any_unverified, "expected at least one row with rate_verified = 0"
