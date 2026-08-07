"""Tests for trade-aware rate analysis and chapter browsing."""

from app import tools


def test_civil_chapters_excludes_zero_item_heads(has_db):
    result = tools.list_chapters(trade="civil")
    chapters = result["chapters"]["civil"]
    numbers = {c["number"] for c in chapters}
    assert len(chapters) == 26
    assert "0.1" not in numbers
    assert "0.2" not in numbers
    assert "0.3" not in numbers


def test_enm_chapters_filter_out_basic_rate_groups(has_db):
    result = tools.list_chapters(trade="enm")
    chapters = result["chapters"]["enm"]
    assert len(chapters) == 41


def test_hort_chapters_returns_thirteen(has_db):
    result = tools.list_chapters(trade="hort")
    chapters = result["chapters"]["hort"]
    assert len(chapters) == 13


def test_all_trades_returned_when_no_trade_given(has_db):
    result = tools.list_chapters()
    assert set(result["chapters"]) == {"civil", "enm", "hort"}
    assert len(result["chapters"]["civil"]) == 26
    assert len(result["chapters"]["enm"]) == 41
    assert len(result["chapters"]["hort"]) == 13


def test_every_chapter_has_items(has_db):
    for trade in ("civil", "enm", "hort"):
        for chapter in tools.list_chapters(trade=trade)["chapters"][trade]:
            assert chapter["items"] > 0, f"{trade} {chapter['number']} has no items"


def test_bare_chapter_one_is_ambiguous(has_db):
    result = tools.browse_chapter("1")
    assert result["ambiguous"] is True
    assert "items" not in result
    keys = {c["trade"] for c in result["candidates"]}
    assert keys == {"enm", "hort"}


def test_hort_chapter_one_returns_priced_items(has_db):
    result = tools.browse_chapter("1", trade="hort")
    assert result["trade"] == "hort"
    assert result["edition"] == "2025"
    assert len(result["items"]) > 0
    assert all(item["rate"] > 0 for item in result["items"])


def test_civil_chapter_one_point_zero_resolves_without_trade(has_db):
    result = tools.browse_chapter("1.0")
    assert result["trade"] == "civil"
    assert result["edition"] == "2023"
    assert len(result["items"]) > 0


def test_bare_rate_analysis_for_ambiguous_code_returns_no_ingredients(has_db):
    result = tools.get_rate_analysis("5.3")
    assert result["ambiguous"] is True
    assert "ingredients" not in result


def _find_reconciled_code(trade):
    """Return a code in trade whose recipe reconciles with its schedule rate."""
    for chapter in tools.list_chapters(trade=trade)["chapters"][trade]:
        for item in tools.browse_chapter(chapter["number"], trade=trade)["items"]:
            result = tools.get_rate_analysis(item["code"], trade=trade)
            if result.get("reliable"):
                return item["code"], result
    raise AssertionError(f"no reconciled analysis found for {trade}")


def test_enm_rate_analysis_reconciles(has_db):
    code, result = _find_reconciled_code("enm")
    assert result["edition"] == "2025"
    assert result["reliable"] is True
    total = round(sum(result["component_totals"].values()), 2)
    assert total == result["ingredient_total"]


def test_hort_rate_analysis_reconciles(has_db):
    code, result = _find_reconciled_code("hort")
    assert result["edition"] == "2025"
    assert result["reliable"] is True
    total = round(sum(result["component_totals"].values()), 2)
    assert total == result["ingredient_total"]


def test_usable_analyses_counts_all_trades(has_db):
    counts = tools.usable_analyses()
    for trade in ("civil", "enm", "hort"):
        assert counts[trade] > 0
