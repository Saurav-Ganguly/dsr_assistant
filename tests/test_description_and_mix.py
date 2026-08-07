"""Tests for the description-mismatch demotion and mix-grade contradiction check."""

import pytest

from app import boq_checks
from app.boq_checks import Finding, check_rows
from app.boq_parse import BoqRow, Edition, RowKind


def priced(excel_row=10, code="15.18", qty=None, rate=None, amount=None,
           unit=None, description=None, kind=RowKind.PRICED):
    """One priced BOQ row, built by keyword so a field rename lands in one place."""
    return BoqRow(
        excel_row=excel_row, code=code, description=description,
        qty=qty, unit=unit, rate=rate, amount=amount, kind=kind,
    )


class TestDescriptionMismatchDemotion:
    def test_unrelated_descriptions_are_info_not_finding(self):
        row = priced(
            excel_row=10,
            code="4.1.3",
            description="PCC M-15 (1:4:8) in foundation below plinth",
        )
        item = {
            "description": "Cement concrete 1:1.5:3 (1 cement: 1.5 coarse sand: 3 graded stone aggregate 20 mm nominal size) for reinforced cement concrete work including mixing, placing in position and compacting.",
            "rate": 5000.0,
        }
        finding = boq_checks._check_description_mismatch(row, item)
        assert finding is not None
        assert finding.severity == "info"
        assert finding.check == "description-mismatch"
        assert "description_score" in finding.detail
        assert "boq_description" in finding.detail
        assert "schedule_description" in finding.detail

    def test_message_no_longer_asserts_defect(self):
        row = priced(
            excel_row=10,
            code="4.1.3",
            description="PCC M-15 (1:4:8) in foundation below plinth",
        )
        item = {"description": "Different schedule description."}
        finding = boq_checks._check_description_mismatch(row, item)
        assert "differ" in finding.message.lower()
        assert "does not match" not in finding.message.lower()
        assert "wrong" not in finding.message.lower()


class TestMixGradeContradiction:
    def test_flags_m15_with_1_4_8(self):
        row = priced(description="Cement concrete 1:4:8 (M-15 PCC)")
        finding = boq_checks._check_mix_grade_contradiction(row)
        assert finding is not None
        assert finding.check == "mix-grade-mismatch"
        assert finding.severity == "info"
        assert finding.detail["nominal_mix"] == "1.0:4.0:8.0"
        assert finding.detail["stated_grade"] == "M15"
        assert finding.detail["expected_grade"] == "M7.5"

    def test_does_not_flag_consistent_1_2_4_m15(self):
        row = priced(description="Cement concrete 1:2:4 (M-15)")
        assert boq_checks._check_mix_grade_contradiction(row) is None

    def test_does_not_flag_mix_without_grade(self):
        row = priced(description="Cement concrete 1:4:8 levelling course")
        assert boq_checks._check_mix_grade_contradiction(row) is None

    def test_does_not_flag_grade_without_mix(self):
        row = priced(description="Cement concrete M-15 PCC")
        assert boq_checks._check_mix_grade_contradiction(row) is None

    def test_does_not_flag_unknown_mix(self):
        row = priced(description="Cement concrete 1:5:10 (M-15)")
        assert boq_checks._check_mix_grade_contradiction(row) is None

    def test_does_not_flag_unknown_grade_with_known_mix(self):
        row = priced(description="Cement concrete 1:4:8 (M-99)")
        finding = boq_checks._check_mix_grade_contradiction(row)
        assert finding is not None
        assert finding.detail["expected_grade"] == "M7.5"
        assert finding.detail["stated_grade"] == "M99"


class TestEidgahCorpus:
    def test_description_mismatches_are_info_and_excluded_from_finding_count(self):
        pytest.importorskip("tests.conftest")
        from tests.conftest import book_path
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        wb = open_workbook(book_path("eidgah"))
        ws = wb[score_sheets(wb)[0].name]
        rows = extract_rows(ws, find_header(ws))
        edition = detect_edition(ws, find_header(ws))
        findings = check_rows(rows, edition)
        mismatches = [f for f in findings if f.check == "description-mismatch"]
        assert mismatches
        assert all(f.severity == "info" for f in mismatches)
        assert not any(
            f.severity == "finding" and f.check == "description-mismatch"
            for f in findings
        )

    def test_mix_grade_mismatch_flags_only_row_20(self):
        pytest.importorskip("tests.conftest")
        from tests.conftest import book_path
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        wb = open_workbook(book_path("eidgah"))
        ws = wb[score_sheets(wb)[0].name]
        rows = extract_rows(ws, find_header(ws))
        edition = detect_edition(ws, find_header(ws))
        findings = check_rows(rows, edition)
        mix_findings = [f for f in findings if f.check == "mix-grade-mismatch"]
        assert len(mix_findings) == 1
        assert mix_findings[0].excel_row == 20
