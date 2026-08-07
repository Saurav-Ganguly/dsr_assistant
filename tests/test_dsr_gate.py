"""DSR-vs-BOQ gating: arithmetic runs on every BOQ, schedule checks only on DSR."""

from app import boq_checks
from app.boq_parse import (
    Edition,
    RowKind,
    assess_dsr,
    detect_edition,
    extract_rows,
    find_header,
    open_workbook,
    score_sheets,
)
from conftest import book_path


def _parse(key):
    """Parsed rows and detected edition for the top-scoring sheet."""
    wb = open_workbook(book_path(key))
    candidates = score_sheets(wb)
    ws = wb[candidates[0].name]
    header = find_header(ws)
    rows = extract_rows(ws, header)
    edition = detect_edition(ws, header)
    return rows, edition


def _assessment(key):
    rows, _ = _parse(key)
    return assess_dsr(rows)


def priced_rows(rows):
    return [r for r in rows if r.kind in (RowKind.PRICED, RowKind.CONTINUATION)]


class TestDsrAssessment:
    def test_non_dsr_export_is_not_dsr(self):
        a = _assessment("non_dsr")
        assert a.looks_like_dsr is False
        assert "0" in a.reason
        assert "21" in a.reason

    def test_culvert_abstract_reads_as_dsr(self):
        a = _assessment("culvert")
        assert a.looks_like_dsr is True
        assert a.well_formed == 22
        assert a.schedule_hits == 22

    def test_eidgah_abstract_reads_as_dsr(self):
        a = _assessment("eidgah")
        assert a.looks_like_dsr is True
        assert a.well_formed == 22
        assert a.schedule_hits == 22

    def test_quickboq_sample_reads_as_dsr(self):
        a = _assessment("quickboq")
        assert a.looks_like_dsr is True
        assert a.well_formed == 14
        assert a.schedule_hits == 14

    def test_ar_rows_do_not_drag_culvert_down(self):
        rows, _ = _parse("culvert")
        assert len(priced_rows(rows)) == 34
        a = assess_dsr(rows)
        assert a.priced == 34
        assert a.well_formed == 22
        assert a.looks_like_dsr is True


class TestScheduleChecksGating:
    def test_non_dsr_schedule_checks_are_suppressed(self):
        rows, edition = _parse("non_dsr")
        findings = boq_checks.check_rows(rows, edition, looks_like_dsr=False)
        checks = {f.check for f in findings}
        assert checks.isdisjoint(
            {
                "unknown-code",
                "rate-variance",
                "unit-mismatch",
                "description-mismatch",
                "heading-priced",
                "quarantined-code",
                "percent-rate",
            }
        )

    def test_non_dsr_arithmetic_still_runs(self):
        rows, edition = _parse("non_dsr")
        findings = boq_checks.check_rows(rows, edition, looks_like_dsr=False)
        arithmetic = [f for f in findings if f.check == "arithmetic"]
        assert len(arithmetic) == 6

    def test_non_dsr_duplicate_code_still_fires(self):
        rows, edition = _parse("non_dsr")
        findings = boq_checks.check_sheet(rows)
        duplicates = [f for f in findings if f.check == "duplicate-code"]
        assert len(duplicates) == 1

    def test_override_treat_as_dsr_runs_unknown_code(self):
        rows, edition = _parse("non_dsr")
        edition = Edition(year=2023, index_pct=edition.index_pct, rebate_pct=edition.rebate_pct)
        findings = boq_checks.check_rows(rows, edition, looks_like_dsr=True)
        unknown = [f for f in findings if f.check == "unknown-code"]
        assert len(unknown) >= 1

    def test_unresolvable_rows_still_reported_when_not_dsr(self):
        rows, edition = _parse("non_dsr")
        # Make one row a numbered rate-analysis row, which is legitimately not resolvable.
        priced = [r for r in rows if r.kind in (RowKind.PRICED, RowKind.CONTINUATION)]
        priced[0].code = "A/R-1"
        findings = boq_checks.check_rows(rows, edition, looks_like_dsr=False)
        unresolvable = [f for f in findings if f.check == "unresolvable-code"]
        assert len(unresolvable) == 1
        assert unresolvable[0].code == "A/R-1"

    def test_spiked_one_dsr_code_still_not_dsr(self):
        rows, edition = _parse("non_dsr")
        priced = [r for r in rows if r.kind in (RowKind.PRICED, RowKind.CONTINUATION)]
        priced[0].code = "1.1.2"
        a = assess_dsr(rows)
        assert a.looks_like_dsr is False
        findings = boq_checks.check_rows(rows, edition, looks_like_dsr=a.looks_like_dsr)
        checks = {f.check for f in findings}
        assert "description-mismatch" not in checks
        assert "unit-mismatch" not in checks
