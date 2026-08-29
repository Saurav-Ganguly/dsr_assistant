"""Shared, lazily-opened handles to the three stores plus the page index."""

import sqlite3
import threading

import chromadb

from . import config, trades

_lock = threading.Lock()
_model = None
_collection = None


def db():
    """Read-only connection to the DSR/DAR system of record."""
    conn = sqlite3.connect(config.SRC_DB, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def page_db():
    conn = sqlite3.connect(config.PAGE_DB, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def embedder():
    global _model
    with _lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(config.EMBED_MODEL, revision=config.EMBED_MODEL_REVISION)
    return _model


def collection():
    global _collection
    with _lock:
        if _collection is None:
            client = chromadb.PersistentClient(path=config.CHROMA_DIR)
            _collection = client.get_collection(config.COLLECTION)
    return _collection


def page_for(code, trade=trades.DEFAULT):
    """Source page and highlight rectangle for an item code, or None."""
    conn = page_db()
    r = conn.execute(
        "SELECT volume, page, x0, y0, x1, y1, page_width, page_height "
        "FROM item_pages WHERE trade = ? AND code = ?", (trade, code)
    ).fetchone()
    conn.close()
    if not r:
        return None
    return {
        "code": code,
        "trade": trade,
        "volume": r["volume"],
        "page": r["page"],
        "rect": [r["x0"], r["y0"], r["x1"], r["y1"]],
        "page_size": [r["page_width"], r["page_height"]],
    }
