"""Edition evidence and schedule-check gating."""

from app import boq_checks
from app.boq_parse import Edition, detect_edition, extract_rows, find_header, open_workbook, score_sheets
from conftest import book_path


def _detect(key):
    """Detect edition on the top-scoring sheet of a sample workbook."""
    wb = open_workbook(book_path(key))
    candidates = score_sheets(wb)
    ws = wb[candidates[0].name]
    header = find_header(ws)
    return detect_edition(ws, header)


def _rows_and_edition(key):
    """Return parsed rows and detected edition for a sample workbook."""
    wb = open_workbook(book_path(key))
    candidates = score_sheets(wb)
    ws = wb[candidates[0].name]
    header = find_header(ws)
    rows = extract_rows(ws, header)
    edition = detect_edition(ws, header)
    return rows, edition


class TestEditionEvidence:
    def test_eidgah_abstract_evidence_names_2023(self):
        edition = _detect("eidgah")
        assert edition.year == 2023
        assert edition.year_evidence
        assert "2023" in edition.year_evidence

    def test_non_dsr_export_has_no_year_or_evidence(self):
        edition = _detect("non_dsr")
        assert edition.year is None
        assert edition.year_evidence is None

    def test_culvert_detection_unchanged(self):
        edition = _detect("culvert")
        assert (edition.year, edition.index_pct, edition.rebate_pct) == (2016, 18.0, 9.5)


class TestUnknownCodeGating:
    def test_non_dsr_export_has_zero_unknown_code_findings(self):
        rows, edition = _rows_and_edition("non_dsr")
        findings = boq_checks.check_rows(rows, edition)
        unknown = [f for f in findings if f.check == "unknown-code"]
        assert len(unknown) == 0

    def test_non_dsr_arithmetic_findings_still_run(self):
        rows, edition = _rows_and_edition("non_dsr")
        findings = boq_checks.check_rows(rows, edition)
        arithmetic = [f for f in findings if f.check == "arithmetic"]
        assert len(arithmetic) == 6

    def test_eidgah_unknown_code_still_fires_for_bad_code(self):
        rows, edition = _rows_and_edition("eidgah")
        bad_row = next(r for r in rows if r.kind.value == "PRICED" and boq_checks.is_resolvable_code(r.code))
        bad_row.code = "NOT.A.REAL.CODE"
        findings = boq_checks.check_rows([bad_row], edition)
        unknown = [f for f in findings if f.check == "unknown-code"]
        assert len(unknown) == 1
        assert unknown[0].code == "NOT.A.REAL.CODE"
