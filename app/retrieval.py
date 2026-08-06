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

# Work on an existing building is a different item from the same work done new, and
# the schedule prices them separately. Nothing in the text distinguishes them: asked
# for "12 mm cement plaster 1:4", bm25 and cosine both put "Repairs to plaster" above
# the new-work item, because the repair description says plaster more often. Only the
# sub-head separates the two.
EXISTING_BUILDING_CHAPTERS = {"14.0", "15.0", "24.0"}

# Masonry below and above plinth are separate items at different rates. Answering a
# superstructure question with a foundation item understates the work.
FOUNDATION_TERMS = ("in foundation", "foundation and plinth", "foundations and plinth",
                    "below plinth", "in footing")
SUPERSTRUCTURE_TERMS = ("superstructure", "super structure", "above plinth")

EXISTING_QUERY_TERMS = ("repair", "patch", "existing", "dismantl", "demolish",
                        "renovat", "renewal", "taking out", "heritage")

# In masonry the thickness is the item. A 7 cm partition and a one brick wall share
# every other word in their descriptions, so without this they rank together.
BRICK_THICKNESS = {"half brick": 115, "one brick": 230, "1 brick": 230,
                   "two brick": 460, "1.5 brick": 345, "one and half brick": 345}
THICKNESS_MM = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|cm)\s+thick")

# "Extra for ..." rows price an addition to another item, not the work itself.
EXTRA_ITEM = re.compile(r"^\s*extra\b", re.I)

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


def work_context(text):
    """Whether a description is for work in foundation or in superstructure."""
    t = (text or "").lower()
    if any(p in t for p in SUPERSTRUCTURE_TERMS):
        return "superstructure"
    if any(p in t for p in FOUNDATION_TERMS):
        return "foundation"
    return None


def thickness_mm(text):
    """The wall thickness a description is priced for, if it names one."""
    t = (text or "").lower()
    for phrase, mm in BRICK_THICKNESS.items():
        if phrase in t:
            return mm
    match = THICKNESS_MM.search(t)
    if match:
        value = float(match.group(1))
        return value * 10 if match.group(2) == "cm" else value
    return None


def _query_intent(query):
    q = (query or "").lower()
    return {
        "location": work_context(q),
        "existing": any(w in q for w in EXISTING_QUERY_TERMS),
        "thickness": thickness_mm(q),
        "extra": bool(EXTRA_ITEM.match(q)) or "extra for" in q,
    }


def _chapter_numbers(codes):
    conn = store.db()
    marks = ",".join("?" * len(codes))
    rows = conn.execute(
        f"""SELECT i.code, s.number FROM dsr_items i
            JOIN sub_heads s ON s.id = i.sub_head_id WHERE i.code IN ({marks})""",
        tuple(codes),
    ).fetchall()
    conn.close()
    return {r["code"]: r["number"] for r in rows}


def _context_weight(item, chapter, intent):
    """Reweight a fused score by whether the item is for the work that was asked about.

    A silent query means new work: the schedule's plain reading of "12 mm cement
    plaster" is plaster being applied, not plaster being repaired.
    """
    text = item.get("full_description")
    weight = 1.0

    is_existing = chapter in EXISTING_BUILDING_CHAPTERS
    if is_existing and not intent["existing"]:
        weight *= 0.3
    elif intent["existing"] and not is_existing:
        weight *= 0.6
    elif intent["existing"] and is_existing:
        weight *= 1.3

    if intent["location"]:
        location = work_context(text)
        if location == intent["location"]:
            weight *= 1.3
        elif location:
            weight *= 0.3

    if intent["thickness"]:
        thickness = thickness_mm(text)
        if thickness and abs(thickness - intent["thickness"]) > 1:
            weight *= 0.3

    if not intent["extra"] and EXTRA_ITEM.match(text or ""):
        weight *= 0.4
    return weight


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

    chapters = _chapter_numbers(list(scores)) if scores else {}
    intent = _query_intent(query)
    for code in scores:
        scores[code] *= _context_weight(items[code], chapters.get(code), intent)

    ordered = sorted(scores, key=lambda c: -scores[c])[:limit]
    out = []
    for code in ordered:
        hit = dict(items[code])
        hit["retrieved_by"] = "+".join(sorted(set(sources[code])))
        hit["fusion_score"] = round(scores[code], 5)
        hit["work_context"] = work_context(hit.get("full_description"))
        hit["chapter"] = chapters.get(code)
        out.append(hit)
    return out
