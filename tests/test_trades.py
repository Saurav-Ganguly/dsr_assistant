"""Tests for the trade registry and trade-aware page lookup."""

import os
import shutil
import sqlite3

import pytest

from app import config, store, trades


@pytest.mark.parametrize("key", list(trades.TRADES.keys()))
def test_trade_has_all_fields(key):
    trade = trades.get(key)
    assert trade.key
    assert trade.label
    assert trade.edition
    assert trade.items
    assert trade.fts
    assert trade.recipes
    assert trade.ingredients
    assert trade.sub_heads


def test_civil_edition_2023():
    assert trades.get("civil").edition == "2023"


def test_enm_edition_2025():
    assert trades.get("enm").edition == "2025"


def test_get_unknown_trade_raises_keyerror():
    with pytest.raises(KeyError):
        trades.get("nope")


def test_trade_tables_exist(has_db):
    conn = sqlite3.connect(config.SRC_DB)
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    table_names = {r[0] for r in rows}
    conn.close()
    for trade in trades.TRADES.values():
        assert trade.items in table_names, trade.items
        assert trade.fts in table_names, trade.fts
        assert trade.recipes in table_names, trade.recipes
        assert trade.ingredients in table_names, trade.ingredients
        assert trade.sub_heads in table_names, trade.sub_heads


def test_store_page_for_default_returns_civil(has_db):
    page = store.page_for("6.4.1")
    assert page is not None
    assert page["trade"] == "civil"
    assert page["volume"] == 1
    assert page["page"] > 0
    assert page["code"] == "6.4.1"
    assert "rect" in page
    assert "page_size" in page


def test_composite_key_allows_colliding_codes():
    """Civil and E&M codes can share a code value without overwriting each other."""
    conn = sqlite3.connect(":memory:")
    conn.execute("""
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
    conn.execute(
        "INSERT OR REPLACE INTO item_pages (trade, code, volume, page) VALUES (?, ?, ?, ?)",
        ("civil", "1.1.2", 1, 10),
    )
    conn.execute(
        "INSERT OR REPLACE INTO item_pages (trade, code, volume, page) VALUES (?, ?, ?, ?)",
        ("enm", "1.1.2", 1, 999),
    )
    conn.row_factory = sqlite3.Row
    rows = {
        r["trade"]: r["page"]
        for r in conn.execute(
            "SELECT trade, page FROM item_pages WHERE code = ?", ("1.1.2",)
        ).fetchall()
    }
    conn.close()
    assert rows == {"civil": 10, "enm": 999}


def test_page_for_filters_by_trade(has_db, tmp_path, monkeypatch):
    """page_for returns the row for the requested trade, not a colliding default."""
    temp_db = tmp_path / "page_index.db"
    shutil.copy(config.PAGE_DB, temp_db)
    conn = sqlite3.connect(str(temp_db))
    civil_page = conn.execute(
        "SELECT page FROM item_pages WHERE trade = ? AND code = ?",
        (trades.DEFAULT, "6.4.1"),
    ).fetchone()[0]
    enm_page = civil_page + 1000
    conn.execute(
        "INSERT OR REPLACE INTO item_pages "
        "(trade, code, volume, page, x0, y0, x1, y1, page_width, page_height, ambiguous, method) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("enm", "6.4.1", 1, enm_page, 0.0, 0.0, 1.0, 1.0, 100.0, 100.0, 0, "test"),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, "PAGE_DB", str(temp_db))

    civil = store.page_for("6.4.1")
    enm = store.page_for("6.4.1", trade="enm")

    assert civil["trade"] == "civil"
    assert civil["page"] == civil_page
    assert enm["trade"] == "enm"
    assert enm["page"] == enm_page
