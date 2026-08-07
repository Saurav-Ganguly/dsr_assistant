"""Unit normalisation must collapse two spellings of the same unit without
introducing false clears on the corpus."""

import pytest

from app import boq_checks
from app.boq_checks import _normalise_unit
from app.boq_parse import BoqRow, Edition, RowKind
from conftest import book_path


class TestNewUnitSpellings:
    def test_m_spelling_map_to_metre(self):
        assert _normalise_unit("m") == "metre"
        assert _normalise_unit("m.") == "metre"

    def test_depth_units_map_to_metre_depth(self):
        assert _normalise_unit("cum/m depth") == "metre depth"
        assert _normalise_unit("cum per m depth") == "metre depth"
        assert _normalise_unit("cum per metre depth") == "metre depth"

    def test_space_separated_area_maps_to_squft(self):
        assert _normalise_unit("sq m") == "sqm"
        assert _normalise_unit("sq.m") == "sqm"

    def test_space_separated_volume_maps_to_cum(self):
        assert _normalise_unit("cu m") == "cum"
        assert _normalise_unit("cu.m") == "cum"

    def test_sq_ft_group_maps_to_sqft(self):
        assert _normalise_unit("sq ft") == "sqft"
        assert _normalise_unit("sq.ft") == "sqft"


class TestExistingUnitSpellings:
    def test_existing_area_and_volume_spellings_unchanged(self):
        assert _normalise_unit("Sqm.") == "sqm"
        assert _normalise_unit("Cum.") == "cum"

    def test_existing_each_and_job_spellings_unchanged(self):
        assert _normalise_unit("nos") == "each"
        assert _normalise_unit("Per Job") == "job"

    def test_existing_mt_and_metre_spellings_unchanged(self):
        assert _normalise_unit("MT") == "mt"
        assert _normalise_unit("Metre") == "metre"


class TestUnrecognisedUnitsPassThrough:
    def test_tonnes_bags_days_unchanged(self):
        assert _normalise_unit("tonnes") == "tonnes"
        assert _normalise_unit("bags") == "bags"
        assert _normalise_unit("days") == "days"


class TestEidgahAbstractOrdering:
    def test_row_14_percent_rate_finding_survives(self):
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        wb = open_workbook(book_path("eidgah"))
        candidates = score_sheets(wb)
        ws = wb[candidates[0].name]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        edition = detect_edition(ws, header)
        findings = boq_checks.check_rows(rows, edition)

        row_14_findings = [f for f in findings if f.excel_row == 14]
        checks = {f.check for f in row_14_findings}

        assert "unit-mismatch" not in checks
        assert "percent-rate" in checks
        assert any(f.code == "2.24.1" and f.check == "percent-rate" for f in row_14_findings)


class TestCulvertAbstractUnitMismatch:
    def test_row_38_genuine_unit_mismatch_survives(self):
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        wb = open_workbook(book_path("culvert"))
        candidates = score_sheets(wb)
        ws = wb[candidates[0].name]
        header = find_header(ws)
        rows = extract_rows(ws, header)
        edition = detect_edition(ws, header)
        findings = boq_checks.check_rows(rows, edition)

        row_38 = [f for f in findings if f.excel_row == 38 and f.check == "unit-mismatch"]
        assert row_38, "expected unit-mismatch on culvert Abstract row 38"
        assert row_38[0].code == "16.60.1"


class TestCorpusUnitMismatchCount:
    def _load_findings(self):
        from app.boq_parse import detect_edition, extract_rows, find_header, open_workbook, score_sheets

        all_findings = []
        for key in ("culvert", "eidgah", "culvert_boq", "non_dsr", "quickboq"):
            wb = open_workbook(book_path(key))
            candidates = score_sheets(wb)
            if not candidates:
                continue
            ws = wb[candidates[0].name]
            header = find_header(ws)
            rows = extract_rows(ws, header) if header else []
            edition = detect_edition(ws, header)
            all_findings.extend(boq_checks.check_rows(rows, edition))
        return all_findings

    def test_total_unit_mismatch_findings_across_corpus(self):
        findings = self._load_findings()
        unit_mismatches = [f for f in findings if f.check == "unit-mismatch"]
        assert len(unit_mismatches) == 1
