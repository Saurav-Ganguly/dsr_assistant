"""Tests for searching across all three CPWD schedule books."""

import pytest

from app import config, store, tools


def _has_chroma():
    try:
        col = store.collection()
        return col.count() > 0
    except Exception:
        return False


@pytest.fixture(scope="session")
def has_chroma():
    if not _has_chroma():
        pytest.skip("Chroma vector collection missing or empty")
    return True


def _all_hits(result):
    return result.get("items", [])


class TestTradeSearch:
    def test_enm_search_returns_only_enm_hits(self, has_db, has_chroma):
        result = tools.search_dsr("wiring for light point", trade="enm")
        hits = _all_hits(result)
        assert len(hits) > 0
        assert all(h["trade"] == "enm" for h in hits)
        assert all(h["edition"] == "2025" for h in hits)

    def test_hort_search_returns_only_hort_hits(self, has_db, has_chroma):
        result = tools.search_dsr("trenching in ordinary soil", trade="hort")
        hits = _all_hits(result)
        assert len(hits) > 0
        assert all(h["trade"] == "hort" for h in hits)

    def test_civil_search_returns_concrete_top_hit(self, has_db, has_chroma):
        result = tools.search_dsr("cement concrete in foundation", trade="civil")
        hits = _all_hits(result)
        assert len(hits) > 0
        assert all(h["trade"] == "civil" for h in hits)
        top = hits[0]
        text = (top.get("description") or "").lower()
        assert "concrete" in text or "cement" in text

    def test_unfiltered_electrical_query_surfaces_enm(self, has_db, has_chroma):
        result = tools.search_dsr("conduit wiring for light point")
        hits = _all_hits(result)
        enm_hits = [h for h in hits if h["trade"] == "enm"]
        assert len(enm_hits) > 0, "expected at least one E&M hit in unfiltered search"

    def test_source_matches_trade(self, has_db, has_chroma):
        result = tools.search_dsr("wiring", limit=8)
        hits = [h for h in _all_hits(result) if h.get("source")]
        for h in hits:
            assert h["source"]["trade"] == h["trade"]

    def test_bare_code_query_returns_civil_item(self, has_db, has_chroma):
        result = tools.search_dsr("6.4.1")
        hits = _all_hits(result)
        assert len(hits) > 0
        assert hits[0]["trade"] == "civil"
        assert hits[0]["code"] == "6.4.1"

    def test_collision_civil_and_enm_5_3_are_separate(self, has_db, has_chroma):
        result = tools.search_dsr("5.3")
        hits = _all_hits(result)
        civil = [h for h in hits if h["trade"] == "civil" and h["code"] == "5.3"]
        enm = [h for h in hits if h["trade"] == "enm" and h["code"] == "5.3"]
        assert len(civil) == 1
        assert len(enm) == 1
        assert civil[0]["rate"] != enm[0]["rate"]
