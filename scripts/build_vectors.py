"""Build the semantic index over all CPWD DSR schedules.

Three deliberate departures from the previous index:

1. Embeds `full_description` (which carries the parent heading) rather than the
   `description` fragment, so "From ground level upto plinth level" is embedded as
   the brickwork item it actually belongs to.
2. Appends the item's DAR rate-analysis ingredients. A user asking about "cement
   mortar and beldar labour" should reach the items whose recipe contains them.
3. Keeps the rate OUT of the embedded text and in metadata only. Numbers add no
   retrievable meaning, and a rate revision must not force a re-embed.

Embeddings are local (bge-small-en-v1.5), so search has no API dependency.
"""

import os
import sqlite3
import sys

import chromadb
from sentence_transformers import SentenceTransformer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import config, trades  # noqa: E402

BATCH = 256


def build_documents(conn, trade):
    """One document per item: heading, full description, unit, recipe ingredients."""
    t = trades.get(trade)
    sub_heads = dict(conn.execute(f"SELECT id, name FROM {t.sub_heads}"))

    ingredients = {}
    for code, desc in conn.execute(
        f"""SELECT dsr_code, description FROM {t.ingredients}
           WHERE description IS NOT NULL AND description <> ''"""
    ):
        ingredients.setdefault(code, []).append(desc)

    rows = conn.execute(f"""
        SELECT code, description, full_description, unit, rate,
               sub_head_id, parent_code, volume
        FROM {t.items}
    """).fetchall()

    docs = []
    for code, desc, full, unit, rate, sh_id, parent, volume in rows:
        head = sub_heads.get(sh_id, "")
        body = full or desc or ""
        parts = []
        if head:
            parts.append(f"Chapter: {head}")
        parts.append(body)
        if unit:
            parts.append(f"Measured in {unit}")

        ing = ingredients.get(code)
        if ing:
            seen, names = set(), []
            for d in ing:
                k = d.strip().lower()
                if k and k not in seen:
                    seen.add(k)
                    names.append(d.strip())
                if len(names) >= 12:
                    break
            parts.append("Rate analysis uses: " + "; ".join(names))

        docs.append({
            "id": f"{trade}:{code}",
            "code": code,
            "text": "\n".join(parts),
            "meta": {
                "trade": trade,
                "edition": t.edition,
                "code": code,
                "description": desc or "",
                "full_description": body,
                "unit": unit or "",
                "rate": float(rate or 0.0),
                "chapter": head,
                "parent_code": parent or "",
                "volume": int(volume or 0),
                "has_recipe": bool(ing),
            },
        })
    return docs


def attach_pages(docs, trade):
    """Fold the PDF page and highlight rectangle into metadata."""
    if not os.path.exists(config.PAGE_DB):
        print("warning: page index missing, citations will have no page")
        return
    idx = sqlite3.connect(config.PAGE_DB)
    pages = {
        (trade, r[0]): r[1:] for r in idx.execute(
            "SELECT code, volume, page, x0, y0, x1, y1 FROM item_pages WHERE trade = ?",
            (trade,),
        )
    }
    idx.close()
    for d in docs:
        p = pages.get((trade, d["code"]))
        d["meta"]["has_page"] = bool(p)
        if p:
            d["meta"]["pdf_volume"] = p[0]
            d["meta"]["pdf_page"] = p[1]


def build_one_trade(client, model, key):
    """Get or create the collection, remove this trade's old docs, add fresh ones."""
    t = trades.get(key)
    conn = sqlite3.connect(config.SRC_DB)
    docs = build_documents(conn, key)
    conn.close()
    attach_pages(docs, key)
    print(f"\nbuilding trade: {key}")
    print(f"  documents built: {len(docs)}")
    print(f"  with recipe ingredients: {sum(1 for d in docs if d['meta']['has_recipe'])}")
    print(f"  with a source page     : {sum(1 for d in docs if d['meta'].get('has_page'))}")

    col = client.get_or_create_collection(
        config.COLLECTION, metadata={"hnsw:space": "cosine"}
    )
    col.delete(where={"trade": key})

    for i in range(0, len(docs), BATCH):
        chunk = docs[i:i + BATCH]
        vecs = model.encode(
            [c["text"] for c in chunk], normalize_embeddings=True, show_progress_bar=False
        )
        col.add(
            ids=[c["id"] for c in chunk],
            documents=[c["text"] for c in chunk],
            metadatas=[c["meta"] for c in chunk],
            embeddings=[v.tolist() for v in vecs],
        )
        print(f"  embedded {min(i + BATCH, len(docs))}/{len(docs)}", end="\r")

    count = len(col.get(where={"trade": key}, include=[])['ids'])
    print(f"\ncollection '{config.COLLECTION}' count for {key}: {count}")


def main(trade_keys=None):
    if not os.path.exists(config.SRC_DB):
        sys.exit(f"source db not found: {config.SRC_DB}")
    os.makedirs(config.CHROMA_DIR, exist_ok=True)

    if not trade_keys:
        trade_keys = list(trades.TRADES)

    model = SentenceTransformer(config.EMBED_MODEL)
    client = chromadb.PersistentClient(path=config.CHROMA_DIR)

    for key in trade_keys:
        if key not in trades.TRADES:
            sys.exit(f"unknown trade: {key}")
        build_one_trade(client, model, key)

    col = client.get_collection(config.COLLECTION)
    print(f"\ntotal documents in '{config.COLLECTION}': {col.count()}")

    if set(trade_keys) == set(trades.TRADES):
        try:
            client.delete_collection("dsr_civil")
            print("removed the superseded 'dsr_civil' collection")
        except Exception:
            pass


if __name__ == "__main__":
    main(sys.argv[1:])
