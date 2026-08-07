"""Checks that need no workbook and no schedule: the pure decision logic."""

import pytest

from app import boq_checks
from app.boq_parse import BoqRow, RowKind


def priced(excel_row=10, code="15.18", qty=None, rate=None, amount=None,
           unit=None, description=None, kind=RowKind.PRICED):
    """One priced BOQ row, built by keyword so a field rename lands in one place."""
    return BoqRow(
        excel_row=excel_row, code=code, description=description,
        qty=qty, unit=unit, rate=rate, amount=amount, kind=kind,
    )


class TestResolvableCode:
    """A/R and M/R rows are priced by their own analysis and are routinely numbered."""

    @pytest.mark.parametrize("code", ["15.18", "4.1.3", "5.22A.6", "2.24.1"])
    def test_schedule_codes_resolve(self, code):
        assert boq_checks.is_resolvable_code(code)

    @pytest.mark.parametrize("code", ["A/R", "A/R-1", "M/R", "M/R-2", "15.60+ A/R"])
    def test_analysis_and_composite_codes_do_not_resolve(self, code):
        assert not boq_checks.is_resolvable_code(code)

    @pytest.mark.parametrize("code", [None, ""])
    def test_blank_does_not_resolve(self, code):
        assert not boq_checks.is_resolvable_code(code)


class TestArithmetic:
    """Multiplication is exact; the only slack is the estimator rounding the product."""

    def test_exact_product_is_clean(self):
        assert boq_checks._check_arithmetic(priced(qty=10, rate=100.0, amount=1000.0)) is None

    def test_rounding_of_a_few_rupees_is_tolerated(self):
        assert boq_checks._check_arithmetic(priced(qty=3.5, rate=1000.0, amount=3500.0)) is None

    def test_a_wrong_product_is_a_finding(self):
        finding = boq_checks._check_arithmetic(priced(qty=10, rate=100.0, amount=9000.0))
        assert finding is not None
        assert finding.check == "arithmetic"
        assert finding.detail["computed_amount"] == 1000.0

    def test_a_missing_component_cannot_be_checked(self):
        assert boq_checks._check_arithmetic(priced(qty=10, rate=None, amount=1000.0)) is None

    def test_half_a_percent_error_on_a_large_row_is_caught(self):
        """0.5% would absorb thousands of rupees; the arithmetic floor must not."""
        finding = boq_checks._check_arithmetic(
            priced(qty=1000, rate=726.8, amount=730_434.0)
        )
        assert finding is not None


class TestDuplicateCodes:
    def test_a_code_on_two_priced_rows_is_reported(self):
        rows = [priced(excel_row=5, code="15.18"), priced(excel_row=9, code="15.18")]
        findings = boq_checks._duplicate_code_findings(rows)
        assert len(findings) == 1
        assert findings[0].detail["appearances"] == 2
        assert findings[0].detail["rows"] == [5, 9]

    def test_a_code_used_once_is_not_reported(self):
        rows = [priced(excel_row=5, code="15.18"), priced(excel_row=9, code="15.59")]
        assert boq_checks._duplicate_code_findings(rows) == []

    def test_repeated_analysis_rows_are_not_duplicates(self):
        """Every A/R row shares the same marker; that is not a duplicated code."""
        rows = [priced(excel_row=5, code="A/R"), priced(excel_row=9, code="A/R")]
        assert boq_checks._duplicate_code_findings(rows) == []

    def test_headings_are_not_counted(self):
        rows = [
            priced(excel_row=5, code="15.18", kind=RowKind.HEADING),
            priced(excel_row=9, code="15.18"),
        ]
        assert boq_checks._duplicate_code_findings(rows) == []


class TestTotalMismatch:
    def test_a_total_that_agrees_is_clean(self):
        rows = [priced(amount=1000.0), priced(amount=2000.0)]
        assert boq_checks._total_mismatch_finding(rows, 3000.0) is None

    def test_a_total_that_disagrees_is_a_finding(self):
        rows = [priced(amount=1000.0), priced(amount=2000.0)]
        finding = boq_checks._total_mismatch_finding(rows, 3500.0)
        assert finding is not None
        assert finding.check == "total-mismatch"
        assert finding.detail["computed_total"] == 3000.0

    def test_check_sheet_runs_the_total_when_one_is_supplied(self):
        rows = [priced(amount=1000.0)]
        findings = boq_checks.check_sheet(rows, stated_total=5000.0)
        assert [f.check for f in findings] == ["total-mismatch"]

    def test_check_sheet_without_a_total_cannot_report_one(self):
        rows = [priced(amount=1000.0)]
        assert boq_checks.check_sheet(rows) == []


class TestUnitNormalisation:
    @pytest.mark.parametrize("written,expected", [
        ("metre", "metre"), ("mtr", "metre"), ("meter", "metre"),
        ("each", "each"), ("no", "each"), ("nos", "each"), ("number", "each"),
        ("sqmtr", "sqm"), ("cumtr", "cum"),
        ("hour", "hours"), ("hrs", "hours"),
        ("job", "job"), ("per job", "job"),
    ])
    def test_known_spellings_collapse(self, written, expected):
        assert boq_checks._normalise_unit(written) == expected

    def test_case_and_trailing_dot_are_ignored(self):
        assert boq_checks._normalise_unit("Nos.") == "each"

    def test_none_stays_none(self):
        assert boq_checks._normalise_unit(None) is None


class TestCloseness:
    def test_a_rate_within_half_a_percent_matches_the_book(self):
        assert boq_checks._close(100.0, 100.4)

    def test_a_rate_outside_half_a_percent_does_not(self):
        assert not boq_checks._close(100.0, 105.0)

    def test_a_missing_side_never_matches(self):
        assert not boq_checks._close(None, 100.0)
