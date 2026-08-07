"""Sheet choice, name-of-work filtering, and dead-lookup removal."""

import pytest

from app.boq_api import _name_of_work
from app.boq_parse import (
    Edition,
    assess_dsr,
    detect_edition,
    extract_rows,
    find_header,
    open_workbook,
    score_sheets,
)
from app.boq_checks import check_rows
from conftest import book_path


class TestSheetChoice:
    def test_culvert_top_two_tie_and_abstract_wins(self, has_db):
        wb = open_workbook(book_path("culvert"))
        candidates = score_sheets(wb)
        names = [c.name for c in candidates[:2]]
        assert "Abstract" in names
        assert "SCHEDULE" in names
        assert candidates[0].name == "Abstract"
        assert candidates[0].score == candidates[1].score

    def test_eidgah_top_two_tie_and_abstract_wins(self, has_db):
        wb = open_workbook(book_path("eidgah"))
        candidates = score_sheets(wb)
        names = [c.name for c in candidates[:2]]
        assert "ABSTRACT" in names
        assert "SCHEDULE" in names
        assert candidates[0].name == "ABSTRACT"
        assert candidates[0].score == candidates[1].score

    def test_tied_flag_is_true_for_both_tied_culvert_sheets(self, has_db):
        wb = open_workbook(book_path("culvert"))
        candidates = score_sheets(wb)
        tied = [c.name for c in candidates if c.tied]
        assert "Abstract" in tied
        assert "SCHEDULE" in tied
        assert len(tied) == 2

    def test_tied_flag_is_false_for_non_dsr_single_candidate(self, has_db):
        wb = open_workbook(book_path("non_dsr"))
        candidates = score_sheets(wb)
        assert candidates
        assert all(not c.tied for c in candidates)


class TestNameOfWork:
    def test_eidgah_name_of_work_ignores_auto_link_instruction(self, has_db):
        wb = open_workbook(book_path("eidgah"))
        ws = wb["ABSTRACT"]
        name = _name_of_work(ws, 3)
        assert "auto-link" not in (name or "")
        assert "MEASUREMENT" not in (name or "")

    def test_culvert_name_of_work_unchanged(self, has_db):
        wb = open_workbook(book_path("culvert"))
        ws = wb["Abstract"]
        name = _name_of_work(ws, 3)
        expected = (
            "Demolishing and reconstruction of 02 Nos. existing culvert "
            "on Bund Drain (RD 1900m and RD 2818m) for the year 2025-26."
        )
        assert name == expected

    def test_non_dsr_name_of_work_is_none(self, has_db):
        wb = open_workbook(book_path("non_dsr"))
        ws = wb[wb.sheetnames[0]]
        name = _name_of_work(ws, 1)
        assert name is None


class TestDescriptionMismatch:
    def test_eidgah_still_has_seven_info_description_mismatches(self, has_db):
        wb = open_workbook(book_path("eidgah"))
        ws = wb["ABSTRACT"]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        edition = detect_edition(ws, header)
        looks_like_dsr = assess_dsr(rows).looks_like_dsr
        findings = check_rows(rows, edition, looks_like_dsr=looks_like_dsr)
        mismatches = [f for f in findings if f.check == "description-mismatch"]
        assert len(mismatches) == 7
        assert all(f.severity == "info" for f in mismatches)
