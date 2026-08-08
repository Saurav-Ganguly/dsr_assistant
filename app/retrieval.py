"""Hybrid retrieval over the DSR: meaning from vectors, exactness from SQL.

Semantic search alone drifts. Asked for "9 inch brick wall" it ranks the chapter-1
carriage entry "Bricks" above actual masonry, because the two really are close in
meaning. Lexical search alone misses "stop water leaking from terrace", which shares
no words with "water proofing treatment". Fusing the two rankings recovers both.
"""

import re

from . import store, trades

CODE_PATTERN = re.compile(r"^\d+(\.\d+)*\s*[A-Za-z]?$")
RRF_K = 60

# Chapter 1 prices the freight on a material, not work done with it. Its entries are
# two words long ("Bricks"), which makes them short enough to outrank real masonry on
# both bm25 and cosine. They belong in a rate analysis, not in a BOQ item search.
# Horticulture has a carriage chapter too, but its sub-heads are named
# "Horticulture Group 1", etc., so this exact name test does not see it there.
CARRIAGE_CHAPTER = "CARRIAGE OF MATERIALS"

# Work on an existing building is a different item from the same work done new, and
# the schedule prices them separately. Nothing in the text distinguishes them: asked
# for "12 mm cement plaster 1:4", bm25 and cosine both put "Repairs to plaster" above
# the new-work item, because the repair description says plaster more often. Only the
# sub-head separates the two. The chapter numbers are civil sub-head numbering;
# E&M numbers chapters 14, 15, 24 with entirely different contents, so this set must
# not apply there.
EXISTING_BUILDING_CHAPTERS = {"14.0", "15.0", "24.0"}

# Masonry below and above plinth are separate items at different rates. Answering a
# superstructure question with a foundation item understates the work.
FOUNDATION_TERMS = ("in foundation", "foundation and plinth", "foundations and plinth",
                    "below plinth", "in footing")
SUPERSTRUCTURE_TERMS = ("superstructure", "super structure", "above plinth")

EXISTING_QUERY_TERMS = ("repair", "patch", "existing", "dismantl", "demolish",
                        "renovat", "renewal", "taking out", "heritage")

# In masonry the thickness is the item. A 7 cm partition and a one brick wall share
# every other word in their descriptions, so without this they rank together. These
# phrases only occur in masonry descriptions, so the rule stays unconditional.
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


def _row_to_item(r, trade):
    return {
        "code": r["code"],
        "description": r["description"],
        "full_description": r["full_description"] or r["description"],
        "unit": r["unit"],
        "rate": r["rate"],
        "parent_code": r["parent_code"],
        "trade": trade,
    }


def _trade_to_meta(trade):
    """Add edition and the display trade label to a hit."""
    t = trades.get(trade)
    return {"trade": trade, "trade_label": t.label, "edition": t.edition}


def by_code(code, trade=None, limit=10):
    """Exact then prefix match. No rate filter: an explicit code request is honoured."""
    code = code.strip()
    if trade is not None:
        targets = [trades.get(trade)]
    else:
        targets = list(trades.TRADES.values())

    conn = store.db()
    by_trade = {}
    try:
        for t in targets:
            rows = conn.execute(
                f"""SELECT code, description, full_description, unit, rate, parent_code
                   FROM {t.items} WHERE code = ? OR code LIKE ?
                   ORDER BY LENGTH(code), code LIMIT ?""",
                (code, code + ".%", limit),
            ).fetchall()
            by_trade[t.key] = [_row_to_item(r, t.key) for r in rows]
    finally:
        conn.close()

    # Interleave by book so every trade's exact match is considered before any
    # trade's children consume the whole limit.
    interleaved = []
    for i in range(limit):
        for t in targets:
            hits = by_trade.get(t.key, [])
            if i < len(hits):
                hit = hits[i]
                hit.update(_trade_to_meta(t.key))
                interleaved.append(hit)
    return interleaved[:limit]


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


def _fts_query(conn, trade, expr, clause, limit):
    t = trades.get(trade)
    return conn.execute(
        f"""SELECT i.code, i.description, i.full_description, i.unit, i.rate,
                   i.parent_code
            FROM {t.fts} f
            JOIN {t.items} i ON i.id = f.rowid
            WHERE {t.fts} MATCH ? {clause}
            ORDER BY bm25({t.fts}) LIMIT ?""",
        (expr, limit),
    ).fetchall()


def keyword(query, trade=trades.DEFAULT, limit=10, priced_only=True, include_carriage=False):
    """Ranked bm25 search in one book, requiring all terms before relaxing to any.

    An OR over common words like "cement" and "plaster" ranks on term frequency
    rather than relevance, so the conjunctive pass runs first and the disjunctive
    one only tops up the tail.
    """
    tokens = _tokens(query)
    if not tokens:
        return []
    quoted = [f'"{t}"' for t in tokens]

    t = trades.get(trade)
    clause = "AND i.rate > 0" if priced_only else ""
    if not include_carriage and trade == "civil":
        clause += (" AND i.sub_head_id NOT IN "
                   "(SELECT id FROM sub_heads WHERE name = '%s')" % CARRIAGE_CHAPTER)

    conn = store.db()
    bad = quarantined()
    rows, seen = [], set()
    try:
        for expr in (" AND ".join(quoted), " OR ".join(quoted)):
            for r in _fts_query(conn, trade, expr, clause, limit + len(bad)):
                if r["code"] in seen:
                    continue
                if trade == "civil" and r["code"] in bad:
                    continue
                seen.add(r["code"])
                hit = _row_to_item(r, trade)
                hit.update(_trade_to_meta(trade))
                rows.append(hit)
            if len(rows) >= limit:
                break
    except Exception:
        pass
    finally:
        conn.close()
    return rows[:limit]


def semantic(query, trade=None, limit=10, priced_only=True, include_carriage=False):
    """Dense retrieval over locally-built embeddings."""
    vec = store.embedder().encode([query], normalize_embeddings=True)[0].tolist()
    filters = []
    if priced_only:
        filters.append({"rate": {"$gt": 0}})
    if not include_carriage:
        filters.append({"chapter": {"$ne": CARRIAGE_CHAPTER}})
    where = filters[0] if len(filters) == 1 else ({"$and": filters} if filters else None)
    if trade is not None:
        trade_filter = {"trade": trade}
        where = trade_filter if where is None else {"$and": [where, trade_filter]}

    res = store.collection().query(
        query_embeddings=[vec], n_results=limit, where=where
    )
    if not res["ids"] or not res["ids"][0]:
        return []
    out = []
    bad = quarantined()
    for meta, dist in zip(res["metadatas"][0], res["distances"][0]):
        if meta["trade"] == "civil" and meta["code"] in bad:
            continue
        hit = {
            "code": meta["code"],
            "description": meta["description"],
            "full_description": meta.get("full_description") or meta["description"],
            "unit": meta["unit"],
            "rate": meta["rate"],
            "parent_code": meta.get("parent_code", ""),
            "similarity": round(1.0 - dist, 4),
            "trade": meta["trade"],
            "trade_label": trades.get(meta["trade"]).label,
            "edition": meta["edition"],
        }
        out.append(hit)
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


def _chapter_numbers(keys_codes):
    """Map (trade, code) to the chapter number for that trade's item."""
    conn = store.db()
    out = {}
    try:
        for key, codes in keys_codes.items():
            if not codes:
                continue
            t = trades.get(key)
            marks = ",".join("?" * len(codes))
            rows = conn.execute(
                f"""SELECT i.code, s.number FROM {t.items} i
                    JOIN {t.sub_heads} s ON s.id = i.sub_head_id WHERE i.code IN ({marks})""",
                tuple(codes),
            ).fetchall()
            for r in rows:
                out[(key, r["code"])] = r["number"]
    finally:
        conn.close()
    return out


def _context_weight(item, chapter, intent):
    """Reweight a fused score by whether the item is for the work that was asked about.

    A silent query means new work: the schedule's plain reading of "12 mm cement
    plaster" is plaster being applied, not plaster being repaired.
    """
    text = item.get("full_description")
    weight = 1.0

    is_civil = item.get("trade") == "civil"
    is_existing = is_civil and chapter in EXISTING_BUILDING_CHAPTERS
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


def _fuse_rankings(rankings):
    """Reciprocal-rank fusion over equal-length rankings.

    Each ranking is enumerated from zero; cosine and bm25 values are not compared.
    """
    scores, items, sources = {}, {}, {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking):
            key = (hit["trade"], hit["code"])
            scores[key] = scores.get(key, 0) + 1.0 / (RRF_K + rank + 1)
            items[key] = hit
            sources.setdefault(key, []).append(hit.get("retrieved_by", "semantic"))
    return scores, items, sources


def search(query, trade=None, limit=8, priced_only=True, include_carriage=False):
    """Reciprocal-rank fusion of the lexical and dense rankings.

    A code goes straight to SQL; nothing else beats an exact key. When no trade is
    named, the dense ranking is global over all books; lexical rankings remain
    per-book because bm25 scores are not comparable across tables.
    """
    query = (query or "").strip()
    if not query:
        return []

    if is_code(query):
        hits = by_code(query, trade, limit)
        if hits:
            for h in hits:
                h["retrieved_by"] = "code"
            return hits

    targets = [trade] if trade is not None else list(trades.TRADES)
    rankings = [semantic(query, trade, limit * 3, priced_only, include_carriage)]
    for key in targets:
        rankings.append(keyword(query, key, limit * 3, priced_only, include_carriage))

    scores, items, sources = _fuse_rankings(rankings)

    keys_codes = {}
    for trade_key, code in scores:
        keys_codes.setdefault(trade_key, set()).add(code)
    chapters = _chapter_numbers(keys_codes)

    intent = _query_intent(query)
    for key in scores:
        scores[key] *= _context_weight(items[key], chapters.get(key), intent)

    ordered = sorted(scores, key=lambda c: -scores[c])[:limit]
    out = []
    for key in ordered:
        hit = dict(items[key])
        hit["retrieved_by"] = "+".join(sorted(set(sources[key])))
        hit["fusion_score"] = round(scores[key], 5)
        hit["work_context"] = work_context(hit.get("full_description"))
        hit["chapter"] = chapters.get(key)
        out.append(hit)
    return out
