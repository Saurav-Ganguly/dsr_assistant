"""Tests for get_rate_analysis component subtotals."""

import pytest

from app import tools


EXPECTED_6261 = {
    "CARRIAGE": 0.0,
    "LABOUR": 1918.27,
    "MATERIAL": 3219.01,
    "OTHER": 37.18,
}


def test_component_totals_for_6261(has_db):
    result = tools.get_rate_analysis("6.26.1")
    assert result["component_totals"] == EXPECTED_6261


def test_component_totals_sum_to_ingredient_total(has_db):
    result = tools.get_rate_analysis("6.26.1")
    assert round(sum(result["component_totals"].values()), 2) == result["ingredient_total"]


def test_absent_component_type_not_zero_filled(has_db):
    result = tools.get_rate_analysis("6.26.1")
    assert "MACHINERY" not in result["component_totals"]


def test_present_zero_component_type_is_kept(has_db):
    result = tools.get_rate_analysis("6.26.1")
    assert "CARRIAGE" in result["component_totals"]
    assert result["component_totals"]["CARRIAGE"] == 0.0


def test_missing_analysis_has_no_component_totals(has_db):
    result = tools.get_rate_analysis("9.99.99")
    assert "component_totals" not in result
    assert "error" in result
