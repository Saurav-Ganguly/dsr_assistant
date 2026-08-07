"""What the parser sees in the real estimates.

These pin structure, not verdicts: which sheet wins, where the header sits, which
edition is stamped on it and how many rows carry a price. A v2 change that moves any
of these has changed how a real estimate is read, which is worth stopping for.
"""

import pytest

from app.boq_parse import (
    RowKind, detect_edition, extract_rows, find_header, open_workbook, score_sheets,
)
from conftest import book_path


def parsed(key):
    """Top-scoring sheet of a sample workbook, with its header, edition and rows."""
    wb = open_workbook(book_path(key))
    candidates = score_sheets(wb)
    if not candidates:
        return None, None, None, []
    ws = wb[candidates[0].name]
    header = find_header(ws)
    rows = extract_rows(ws, header) if header else []
    return candidates, header, detect_edition(ws, header), rows


def priced_rows(rows):
    return [r for r in rows if r.kind in (RowKind.PRICED, RowKind.CONTINUATION)]


class TestCulvertEstimate:
    """DSR 2016 with a cost index and a rebate, and rate-analysis rows throughout."""

    def test_header_and_columns(self):
        _, header, _, _ = parsed("culvert")
        assert header.row == 3
        assert header.columns == {
            "code": 1, "description": 3, "qty": 4, "unit": 5, "rate": 8, "amount": 9,
        }

    def test_edition_carries_index_and_rebate(self):
        _, _, edition, _ = parsed("culvert")
        assert (edition.year, edition.index_pct, edition.rebate_pct) == (2016, 18.0, 9.5)

    def test_row_counts(self):
        _, _, _, rows = parsed("culvert")
        assert len(rows) == 36
        assert len(priced_rows(rows)) == 34

    def test_every_priced_row_carries_qty_rate_and_amount(self):
        _, _, _, rows = parsed("culvert")
        complete = [
            r for r in priced_rows(rows)
            if r.qty is not None and r.rate is not None and r.amount is not None
        ]
        assert len(complete) == 34

    def test_analysis_and_composite_codes_survive_parsing(self):
        _, _, _, rows = parsed("culvert")
        codes = [r.code for r in priced_rows(rows)]
        assert codes[0] == "A/R"
        assert "15.60+ A/R" in codes


class TestEidgahBridge:
    def test_header_and_edition(self):
        _, header, edition, _ = parsed("eidgah")
        assert header.row == 2
        assert edition.year == 2023

    def test_numbered_analysis_rows_are_read_as_written(self):
        _, _, _, rows = parsed("eidgah")
        codes = [r.code for r in priced_rows(rows)]
        assert codes[:2] == ["A/R-1", "A/R-2"]

    def test_row_counts(self):
        _, _, _, rows = parsed("eidgah")
        assert len(priced_rows(rows)) == 29


class TestNonDsrExport:
    """A priced commercial BOQ whose code column holds prose, not DSR codes."""

    def test_it_is_accepted_today(self):
        candidates, header, _, _ = parsed("non_dsr")
        assert candidates[0].name == "Detailed BOQ"
        assert header is not None

    def test_no_edition_can_be_detected(self):
        _, _, edition, _ = parsed("non_dsr")
        assert (edition.year, edition.index_pct, edition.rebate_pct) == (None, None, None)

    def test_the_code_column_holds_english_prose(self):
        _, _, _, rows = parsed("non_dsr")
        codes = [r.code for r in priced_rows(rows)]
        assert len(codes) == 21
        assert "PPC Cement" in codes


class TestQuickBoqSample:
    """Well-formed DSR codes, but nothing on the sheet names an edition."""

    def test_codes_are_well_formed(self):
        _, _, _, rows = parsed("quickboq")
        codes = [r.code for r in priced_rows(rows)]
        assert codes[:3] == ["4.1.3", "4.1.10", "5.2.2"]
        assert "5.22A.6" in codes

    def test_shape_alone_cannot_place_the_edition(self):
        _, _, edition, _ = parsed("quickboq")
        assert edition.year is None


class TestDocumentsAreDeclined:
    """The one admission test that works: a document with no BOQ header is refused."""

    @pytest.mark.parametrize("relative", [
        "../Annexure-IV Audit Universe 2025-26 dated 06.03.2025 (2) (1).xlsx",
    ])
    def test_a_document_scores_no_sheet(self, relative):
        import os
        from app import config
        path = os.path.join(config.DSR_ROOT, *relative.split("/"))
        if not os.path.exists(path):
            pytest.skip(f"missing: {path}")
        assert score_sheets(open_workbook(path)) == []
