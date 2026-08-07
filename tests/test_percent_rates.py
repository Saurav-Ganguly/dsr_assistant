"""Percent-rate items must not be read as rupee rates."""

import pytest

from app import boq_checks, tools
from app.boq_checks import _check_percent_rate, _check_rate_variance
from app.boq_parse import BoqRow, Edition, RowKind
from conftest import book_path


def _row(code, rate, excel_row=10, qty=None, unit=None, description=None, kind=RowKind.PRICED):
    return BoqRow(
        excel_row=excel_row,
        code=code,
        description=description,
        qty=qty,
        unit=unit,
        rate=rate,
        amount=None,
        kind=kind,
    )


class TestRateKindIsSurface:
    def test_percent_item_reports_percent_kind(self, has_db):
        item = tools.get_item("2.24.1", trade="civil")
        assert item["rate_kind"] == "percent"

    def test_rupee_item_reports_rupees_kind(self, has_db):
        item = tools.get_item("1.1.2", trade="civil")
        assert item["rate_kind"] == "rupees"


class TestPercentRateCheck:
    def test_fires_for_row_quoting_a_rate(self, has_db):
        item = tools.get_item("2.24.1", trade="civil")
        finding = _check_percent_rate(_row("2.24.1", 20.0), item)
        assert finding is not None
        assert finding.check == "percent-rate"
        assert finding.severity == "finding"
        assert "%" in finding.message
        assert "per metre of depth" in finding.message
        assert finding.detail["quoted_rate"] == 20.0
        assert finding.detail["schedule_figure"] == 20.0
        assert finding.detail["rate_kind"] == "percent"

    def test_quiet_when_no_rate_is_quoted(self, has_db):
        item = tools.get_item("2.24.1", trade="civil")
        assert _check_percent_rate(_row("2.24.1", None), item) is None


class TestRateVarianceNoLongerFalselyClears:
    def test_rate_variance_none_for_percent_item(self, has_db):
        item = tools.get_item("2.24.1", trade="civil")
        row = _row("2.24.1", 999.0)
        edition = Edition(year=2023, index_pct=None, rebate_pct=None)
        assert _check_rate_variance(row, item, edition) is None

    def test_rate_variance_still_works_for_rupee_item(self, has_db):
        item = tools.get_item("1.1.2", trade="civil")
        row = _row("1.1.2", 1.0)
        edition = Edition(year=2023, index_pct=None, rebate_pct=None)
        finding = _check_rate_variance(row, item, edition)
        assert finding is not None
        assert finding.check == "rate-variance"


class TestEidgahAbstract:
    def test_row_14_carries_percent_rate_finding(self, has_db):
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        wb = open_workbook(book_path("eidgah"))
        candidates = score_sheets(wb)
        ws = wb[candidates[0].name]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        edition = detect_edition(ws, header)
        findings = boq_checks.check_rows(rows, edition)
        row_14 = [f for f in findings if f.excel_row == 14 and f.check == "percent-rate"]
        assert row_14, f"expected percent-rate finding on excel row 14, got: {[f.check for f in findings]}"
        assert row_14[0].code == "2.24.1"


class TestCulvertAbstract:
    def test_no_percent_rate_findings(self, has_db):
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        wb = open_workbook(book_path("culvert"))
        candidates = score_sheets(wb)
        ws = wb[candidates[0].name]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        edition = detect_edition(ws, header)
        findings = boq_checks.check_rows(rows, edition)
        percent_findings = [f for f in findings if f.check == "percent-rate"]
        assert percent_findings == []
