"""Build the semantic index over CPWD DSR civil items.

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

from app import trades  # noqa: E402

DSR_ROOT = os.path.abspath(os.path.join(ROOT, "..", "dsr"))
SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
IDX_DB = os.path.join(ROOT, "data", "page_index.db")
CHROMA_DIR = os.path.join(ROOT, "data", "chroma")

MODEL = "BAAI/bge-small-en-v1.5"
COLLECTION = "dsr_civil"
BATCH = 256


def build_documents(conn):
    """One document per item: heading, full description, unit, recipe ingredients."""
    sub_heads = dict(conn.execute("SELECT id, name FROM sub_heads"))

    ingredients = {}
    for code, desc in conn.execute(
        """SELECT dsr_code, description FROM dar_ingredients
           WHERE description IS NOT NULL AND description <> ''"""
    ):
        ingredients.setdefault(code, []).append(desc)

    rows = conn.execute("""
        SELECT code, description, full_description, unit, rate,
               sub_head_id, parent_code, volume
        FROM dsr_items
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

        # Distinct ingredient names, capped so a long recipe cannot swamp the item.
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
            "id": code,
            "text": "\n".join(parts),
            "meta": {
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


def attach_pages(docs):
    """Fold the PDF page and highlight rectangle into metadata."""
    if not os.path.exists(IDX_DB):
        print("warning: page index missing, citations will have no page")
        return
    idx = sqlite3.connect(IDX_DB)
    pages = {
        r[0]: r[1:] for r in idx.execute(
            "SELECT code, volume, page, x0, y0, x1, y1 FROM item_pages WHERE trade = ?",
            (trades.DEFAULT,),
        )
    }
    idx.close()
    for d in docs:
        p = pages.get(d["id"])
        d["meta"]["has_page"] = bool(p)
        if p:
            d["meta"]["pdf_volume"] = p[0]
            d["meta"]["pdf_page"] = p[1]


def main():
    conn = sqlite3.connect(SRC_DB)
    docs = build_documents(conn)
    conn.close()
    attach_pages(docs)
    print(f"documents built: {len(docs)}")
    print(f"  with recipe ingredients: {sum(1 for d in docs if d['meta']['has_recipe'])}")
    print(f"  with a source page     : {sum(1 for d in docs if d['meta'].get('has_page'))}")

    model = SentenceTransformer(MODEL)
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})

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

    print(f"\ncollection '{COLLECTION}' count: {col.count()}")


if __name__ == "__main__":
    main()
