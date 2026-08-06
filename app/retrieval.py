"""Hybrid retrieval over the DSR: meaning from vectors, exactness from SQL.

Semantic search alone drifts. Asked for "9 inch brick wall" it ranks the chapter-1
carriage entry "Bricks" above actual masonry, because the two really are close in
meaning. Lexical search alone misses "stop water leaking from terrace", which shares
no words with "water proofing treatment". Fusing the two rankings recovers both.
"""

import re

from . import store

CODE_PATTERN = re.compile(r"^\d+(\.\d+)*\s*[A-Za-z]?$")
RRF_K = 60

# Chapter 1 prices the freight on a material, not work done with it. Its entries are
# two words long ("Bricks"), which makes them short enough to outrank real masonry on
# both bm25 and cosine. They belong in a rate analysis, not in a BOQ item search.
CARRIAGE_CHAPTER = "CARRIAGE OF MATERIALS"

_quarantine = None


def quarantined():
    """Codes whose stored rate is provably not a rate. See scripts/build_quarantine.py."""
    global _quarantine
    if _quarantine is None:
        conn = store.page_db()
        try:
            _quarantine = {r["code"] for r in conn.execute("SELECT code FROM quarantine")}
        except Exception:
            _quarantine = set()
        finally:
            conn.close()
    return _quarantine


def is_code(query):
    return bool(CODE_PATTERN.match(query.strip()))


def _row_to_item(r):
    return {
        "code": r["code"],
        "description": r["description"],
        "full_description": r["full_description"] or r["description"],
        "unit": r["unit"],
        "rate": r["rate"],
        "parent_code": r["parent_code"],
    }


def by_code(code, limit=10):
    """Exact then prefix match. No rate filter: an explicit code request is honoured."""
    conn = store.db()
    code = code.strip()
    rows = conn.execute(
        """SELECT code, description, full_description, unit, rate, parent_code
           FROM dsr_items WHERE code = ? OR code LIKE ?
           ORDER BY LENGTH(code), code LIMIT ?""",
        (code, code + ".%", limit),
    ).fetchall()
    conn.close()
    return [_row_to_item(r) for r in rows]


STOPWORDS = {"the", "of", "in", "for", "and", "a", "to", "is", "on", "with", "what"}


def _tokens(query):
    """Split on non-alphanumerics, then at digit/letter boundaries.

    The schedule prints "12 mm", so a user typing "12mm" must still match. Without
    the split that token - the most discriminating one in the query - matches nothing.
    """
    out = []
    for raw in re.findall(r"[A-Za-z0-9]+", query.lower()):
        out.extend(p for p in re.split(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", raw) if p)
    return [t for t in out if t not in STOPWORDS]


def _fts_query(conn, expr, clause, limit):
    return conn.execute(
        f"""SELECT i.code, i.description, i.full_description, i.unit, i.rate,
                   i.parent_code
            FROM dsr_items_fts f
            JOIN dsr_items i ON i.id = f.rowid
            WHERE dsr_items_fts MATCH ? {clause}
            ORDER BY bm25(dsr_items_fts) LIMIT ?""",
        (expr, limit),
    ).fetchall()


def keyword(query, limit=10, priced_only=True, include_carriage=False):
    """Ranked bm25 search, requiring all terms before relaxing to any.

    An OR over common words like "cement" and "plaster" ranks on term frequency
    rather than relevance, so the conjunctive pass runs first and the disjunctive
    one only tops up the tail.
    """
    tokens = _tokens(query)
    if not tokens:
        return []
    quoted = [f'"{t}"' for t in tokens]
    clause = "AND i.rate > 0" if priced_only else ""
    if not include_carriage:
        clause += (" AND i.sub_head_id NOT IN "
                   "(SELECT id FROM sub_heads WHERE name = '%s')" % CARRIAGE_CHAPTER)

    conn = store.db()
    bad = quarantined()
    rows, seen = [], set()
    try:
        for expr in (" AND ".join(quoted), " OR ".join(quoted)):
            for r in _fts_query(conn, expr, clause, limit + len(bad)):
                if r["code"] not in seen and r["code"] not in bad:
                    seen.add(r["code"])
                    rows.append(r)
            if len(rows) >= limit:
                break
    except Exception:
        pass
    finally:
        conn.close()
    return [_row_to_item(r) for r in rows[:limit]]


def semantic(query, limit=10, priced_only=True, include_carriage=False):
    """Dense retrieval over locally-built embeddings."""
    vec = store.embedder().encode([query], normalize_embeddings=True)[0].tolist()
    filters = []
    if priced_only:
        filters.append({"rate": {"$gt": 0}})
    if not include_carriage:
        filters.append({"chapter": {"$ne": CARRIAGE_CHAPTER}})
    where = filters[0] if len(filters) == 1 else ({"$and": filters} if filters else None)
    res = store.collection().query(
        query_embeddings=[vec], n_results=limit, where=where
    )
    if not res["ids"] or not res["ids"][0]:
        return []
    out = []
    bad = quarantined()
    for meta, dist in zip(res["metadatas"][0], res["distances"][0]):
        if meta["code"] in bad:
            continue
        out.append({
            "code": meta["code"],
            "description": meta["description"],
            "full_description": meta.get("full_description") or meta["description"],
            "unit": meta["unit"],
            "rate": meta["rate"],
            "parent_code": meta.get("parent_code", ""),
            "similarity": round(1.0 - dist, 4),
        })
    return out


def search(query, limit=8, priced_only=True, include_carriage=False):
    """Reciprocal-rank fusion of the lexical and dense rankings.

    A code goes straight to SQL; nothing else beats an exact key.
    """
    query = (query or "").strip()
    if not query:
        return []

    if is_code(query):
        hits = by_code(query, limit)
        if hits:
            for h in hits:
                h["retrieved_by"] = "code"
            return hits

    dense = semantic(query, limit * 3, priced_only, include_carriage)
    lexical = keyword(query, limit * 3, priced_only, include_carriage)

    scores, items, sources = {}, {}, {}
    for rank, hit in enumerate(dense):
        scores[hit["code"]] = scores.get(hit["code"], 0) + 1.0 / (RRF_K + rank + 1)
        items[hit["code"]] = hit
        sources.setdefault(hit["code"], []).append("semantic")
    for rank, hit in enumerate(lexical):
        scores[hit["code"]] = scores.get(hit["code"], 0) + 1.0 / (RRF_K + rank + 1)
        items.setdefault(hit["code"], hit)
        sources.setdefault(hit["code"], []).append("keyword")

    ordered = sorted(scores, key=lambda c: -scores[c])[:limit]
    out = []
    for code in ordered:
        hit = dict(items[code])
        hit["retrieved_by"] = "+".join(sorted(set(sources[code])))
        hit["fusion_score"] = round(scores[code], 5)
        out.append(hit)
    return out
