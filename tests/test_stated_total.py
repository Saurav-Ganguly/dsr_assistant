"""Tests for stated-total parsing and the total-mismatch check."""

import pytest

from app import boq_checks
from app.boq_parse import BoqRow, RowKind, extract_rows, find_header, find_stated_total, open_workbook
from conftest import book_path


def priced(excel_row=10, amount=0.0, kind=RowKind.PRICED):
    """A minimal priced BOQ row for synthetic tests."""
    return BoqRow(excel_row=excel_row, code=None, amount=amount, kind=kind)


def note(excel_row=10, amount=0.0):
    """A note row carrying an amount, as seen on real abstracts."""
    return BoqRow(excel_row=excel_row, code=None, amount=amount, kind=RowKind.NOTE)


class TestTotalMismatchComputation:
    def test_note_subtotal_is_not_double_counted(self):
        rows = [
            priced(excel_row=1, amount=1000.0),
            priced(excel_row=2, amount=2000.0),
            note(excel_row=3, amount=3000.0),
        ]
        assert boq_checks._total_mismatch_finding(rows, 3000.0) is None


class TestFindStatedTotal:
    def test_culvert_abstract_returns_first_total(self):
        wb = open_workbook(book_path("culvert"))
        ws = wb["Abstract"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        assert find_stated_total(ws, header, rows) == 13978459

    def test_eidgah_abstract_prefers_sub_total_over_grand_total(self):
        wb = open_workbook(book_path("eidgah"))
        ws = wb["ABSTRACT"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        assert find_stated_total(ws, header, rows) == pytest.approx(7711549.0565)

    def test_quickboq_sample_has_no_labelled_total(self):
        wb = open_workbook(book_path("quickboq"))
        ws = wb["Abstract of Cost"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        assert find_stated_total(ws, header, rows) is None


class TestCheckSheetWithParsedTotal:
    def test_culvert_has_no_total_mismatch(self):
        wb = open_workbook(book_path("culvert"))
        ws = wb["Abstract"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        stated_total = find_stated_total(ws, header, rows)
        findings = boq_checks.check_sheet(rows, stated_total)
        assert "total-mismatch" not in [f.check for f in findings]

    def test_eidgah_has_no_total_mismatch(self):
        wb = open_workbook(book_path("eidgah"))
        ws = wb["ABSTRACT"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        stated_total = find_stated_total(ws, header, rows)
        findings = boq_checks.check_sheet(rows, stated_total)
        assert "total-mismatch" not in [f.check for f in findings]

    def test_quickboq_has_no_total_mismatch(self):
        wb = open_workbook(book_path("quickboq"))
        ws = wb["Abstract of Cost"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        stated_total = find_stated_total(ws, header, rows)
        findings = boq_checks.check_sheet(rows, stated_total)
        assert "total-mismatch" not in [f.check for f in findings]

    def test_synthetic_mismatch_produces_one_finding(self):
        rows = [
            priced(excel_row=1, amount=1000.0),
            priced(excel_row=2, amount=2000.0),
        ]
        findings = boq_checks.check_sheet(rows, stated_total=4000.0)
        assert [f.check for f in findings] == ["total-mismatch"]
