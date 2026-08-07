"""Conversion factors are a lookup, not a judgement, so they get pinned here."""

import pytest

from app import units


def test_foot_to_metre_is_not_ten_times_the_truth():
    result = units.convert(1, "ft", "m")
    assert result["value"] == pytest.approx(0.3048)


def test_area_factor_is_the_length_factor_squared():
    result = units.convert(1, "sqft", "sqm")
    assert result["value"] == pytest.approx(0.3048**2, rel=1e-6)


def test_volume_factor_is_the_length_factor_cubed():
    result = units.convert(1, "cuft", "cum")
    assert result["value"] == pytest.approx(0.3048**3, abs=1e-6)


def test_litre_is_a_volume():
    result = units.convert(1000, "litre", "cum")
    assert result["value"] == pytest.approx(1.0)


def test_mixing_dimensions_is_an_error():
    assert "error" in units.convert(1, "m", "sqm")


def test_unknown_unit_reports_what_it_knows():
    result = units.convert(1, "furlong", "m")
    assert "error" in result
    assert "known_units" in result


@pytest.mark.parametrize("alias", ["sq m", "sq.m", "m2", "square metre"])
def test_area_aliases_all_resolve(alias):
    assert units.convert(1, alias, "sqm")["value"] == pytest.approx(1.0)
