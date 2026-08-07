"""Read a BOQ workbook and extract priced rows with edition metadata."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import re
from typing import Any

import openpyxl
from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from . import trades


class RowKind(Enum):
    HEADING = "HEADING"
    PRICED = "PRICED"
    CONTINUATION = "CONTINUATION"
    NOTE = "NOTE"
    UNPARSEABLE = "UNPARSEABLE"


@dataclass
class SheetCandidate:
    name: str
    score: int
    reason: str
    is_hidden: bool = False
    has_ref_error: bool = False
    tied: bool = False


@dataclass
class HeaderInfo:
    row: int
    columns: dict[str, int]


@dataclass
class Edition:
    year: int | None
    index_pct: float | None
    rebate_pct: float | None
    year_evidence: str | None = None


@dataclass
class BoqRow:
    excel_row: int
    code: str | None
    code_ambiguous: bool = False
    description: str | None = None
    qty: float | None = None
    unit: str | None = None
    rate: float | None = None
    amount: float | None = None
    kind: RowKind = RowKind.UNPARSEABLE


_HEADER_KEYWORDS = {
    "code": {"dsr", "code", "item"},
    "description": {"description", "particulars", "item of work"},
    "qty": {"qty", "quantity"},
    "unit": {"unit"},
    "rate": {"rate"},
    "amount": {"amount", "cost"},
}

_STOP_PATTERNS = (
    re.compile(r"^\s*TOTAL\b", re.IGNORECASE),
    re.compile(r"^\s*GRAND\s+TOTAL\b", re.IGNORECASE),
    re.compile(r"^\s*Add\b.*%", re.IGNORECASE),
    re.compile(r"^\s*Say\s+Rs", re.IGNORECASE),
)

_TOTAL_LABEL_RE = re.compile(r"^\s*(TOTAL|SUB[ -]TOTAL|GRAND TOTAL)\b", re.IGNORECASE)

_DSR_YEAR_RE = re.compile(r"DSR\s*(20\d\d)", re.IGNORECASE)
_INDEX_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*cost\s*index", re.IGNORECASE)
_REBATE_PCT_RE = re.compile(r"less\s*(\d+(?:\.\d+)?)\s*%", re.IGNORECASE)
_DSR_YEAR_ANYWHERE_RE = re.compile(r"\b(20\d\d)\b")

_DSR_CODE_SHAPE_RE = re.compile(r"^\d+[A-Za-z]?(\.\d+[A-Za-z]?)+$")

_DSR_HITS_NEEDED = 1

_DSR_MIN_WELL_FORMED = 3
_DSR_MIN_WELL_FORMED_FRACTION = 0.30
_DSR_MIN_SCHEDULE_HIT_FRACTION = 0.50


@dataclass
class DsrAssessment:
    looks_like_dsr: bool
    well_formed: int
    priced: int
    schedule_hits: int | None
    reason: str


def open_workbook(path: str | Path) -> Workbook:
    """Open an .xlsx workbook with cached formulas replaced by their values."""
    return openpyxl.load_workbook(path, data_only=True)


def _visible_text(cell: Cell) -> str:
    """Return the displayed text of a cell, reading merged cells from top-left."""
    if cell is None:
        return ""
    if cell.value is None:
        return ""
    return str(cell.value).strip()


def _is_merge_continuation(ws: Worksheet, row: int, col: int) -> bool:
    """True if this cell is covered by a merged range but is not its top-left.

    Only the top-left of a merge can hold a value, so a continuation column is
    never where the data is even though it reads as if it carried the header.
    """
    cell = ws.cell(row=row, column=col)
    for merged_range in ws.merged_cells.ranges:
        if cell.coordinate in merged_range:
            return (row, col) != (merged_range.min_row, merged_range.min_col)
    return False


def _header_text(ws: Worksheet, row: int, col: int) -> str:
    """Read a header cell, including merged ranges, normalised for matching."""
    cell = ws.cell(row=row, column=col)
    for merged_range in ws.merged_cells.ranges:
        if cell.coordinate in merged_range:
            top_left = ws.cell(row=merged_range.min_row, column=merged_range.min_col)
            return _visible_text(top_left).lower()
    text = _visible_text(cell).lower()
    # Ignore whitespace-only cells used for layout.
    if text and not text.strip():
        return ""
    return text


def _count_priced_rows(ws: Worksheet, header: HeaderInfo) -> int:
    """Count rows below the header that look like priced items."""
    count = 0
    desc_col = header.columns.get("description")
    qty_col = header.columns.get("qty")
    rate_col = header.columns.get("rate")
    unit_col = header.columns.get("unit")
    if qty_col is None or rate_col is None:
        return 0
    for row_idx in range(header.row + 1, ws.max_row + 1):
        if _is_stop_row([ws.cell(row=row_idx, column=c).value for c in range(1, ws.max_column + 1)]):
            break
        qty_cell = ws.cell(row=row_idx, column=qty_col)
        rate_cell = ws.cell(row=row_idx, column=rate_col)
        unit_cell = ws.cell(row=row_idx, column=unit_col) if unit_col else None
        desc = _visible_text(ws.cell(row=row_idx, column=desc_col)) if desc_col else ""
        has_unit = unit_cell is not None and bool(_visible_text(unit_cell))
        has_desc = bool(desc)
        if isinstance(qty_cell.value, (int, float)) and isinstance(rate_cell.value, (int, float)) and (has_desc or has_unit):
            count += 1
    return count


def _find_description_column(ws: Worksheet, header: HeaderInfo) -> HeaderInfo:
    """When the description header is unlabelled, map the text column between code and qty."""
    if "description" in header.columns:
        return header
    qty_col = header.columns.get("qty")
    code_col = header.columns.get("code")
    if qty_col is None:
        return header
    left = code_col if code_col is not None else 1
    for col_idx in range(left, qty_col):
        if col_idx in header.columns.values():
            continue
        cell = ws.cell(row=header.row + 1, column=col_idx)
        text = _visible_text(cell)
        if len(text) > 30:
            header.columns["description"] = col_idx
            return header
    return header


def _sheet_has_ref_error(ws: Worksheet) -> bool:
    """Return True if any cell in the sheet contains a #REF! or #VALUE! error."""
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and ("#REF!" in cell.value or "#VALUE!" in cell.value):
                return True
    return False


def is_resolvable_code(code: str | None) -> bool:
    """True for codes that can be looked up directly in the DSR schedule.

    A/R and M/R rows are priced by their own rate analysis and are routinely
    numbered (A/R-1, A/R-2), so the marker has to be matched anywhere in the code
    rather than as the whole of it. Matching only the bare form reports every
    numbered analysis row as a code missing from the schedule.
    """
    if not code:
        return False
    upper = code.upper()
    return "A/R" not in upper and "M/R" not in upper and "+" not in upper


def is_well_formed_dsr_code(code: str | None) -> bool:
    """True if the code matches the N.N or N.N.N DSR shape with optional segment letters."""
    return bool(code and _DSR_CODE_SHAPE_RE.match(code))


def assess_dsr(rows: list[BoqRow]) -> DsrAssessment:
    """Decide whether these priced rows are drawn from the DSR schedule.

    Only resolvable codes (not A/R, M/R or composite) are counted, because the
    question is whether the codes that could be schedule items actually are.
    The gate uses three cheap measurements: enough well-formed codes, a large
    enough fraction of priced rows that are well-formed, and a large enough
    fraction of those well-formed codes that exist in the schedule.
    """
    priced_rows = [r for r in rows if r.kind in (RowKind.PRICED, RowKind.CONTINUATION)]
    priced = len(priced_rows)
    resolvable = [r for r in priced_rows if is_resolvable_code(r.code)]
    well_formed = [r for r in resolvable if is_well_formed_dsr_code(r.code)]
    well_formed_count = len(well_formed)

    # Avoid importing heavy modules at module load; keep the lookup local.
    from . import tools

    schedule_hits = sum(
        1 for r in well_formed if "error" not in tools.get_item(r.code or "", trade=trades.DEFAULT)
    )

    well_formed_fraction = well_formed_count / priced if priced else 0.0
    schedule_hit_fraction = schedule_hits / well_formed_count if well_formed_count else 0.0

    looks_like_dsr = (
        well_formed_count >= _DSR_MIN_WELL_FORMED
        and well_formed_fraction >= _DSR_MIN_WELL_FORMED_FRACTION
        and schedule_hit_fraction >= _DSR_MIN_SCHEDULE_HIT_FRACTION
    )

    if well_formed_count == 0:
        reason = f"0 of {priced} codes match DSR format, 0 found in DSR 2023"
    else:
        reason = (
            f"{well_formed_count} of {priced} codes match DSR format "
            f"({well_formed_fraction:.0%}), {schedule_hits} found in DSR 2023 "
            f"({schedule_hit_fraction:.0%})"
        )

    return DsrAssessment(
        looks_like_dsr=looks_like_dsr,
        well_formed=well_formed_count,
        priced=priced,
        schedule_hits=schedule_hits,
        reason=reason,
    )


def _match_header_row(ws: Worksheet) -> HeaderInfo | None:
    """Find the first row in the first 15 rows that matches enough header keywords."""
    rate_keywords = _HEADER_KEYWORDS["rate"]
    for row_idx in range(1, min(16, ws.max_row + 1)):
        columns: dict[str, int] = {}
        rate_candidates: list[int] = []
        for col_idx in range(1, ws.max_column + 1):
            text = _header_text(ws, row_idx, col_idx)
            if not text:
                continue
            # Track every column that looks like a rate so we can pick the one
            # the amount column actually uses (e.g. indexed rate vs base rate).
            if any(kw in text for kw in rate_keywords) and not _is_merge_continuation(ws, row_idx, col_idx):
                rate_candidates.append(col_idx)
            for col_name, keywords in _HEADER_KEYWORDS.items():
                if col_name in columns:
                    continue
                # A cell that names a rate (e.g. "Rate after adding ... cost index")
                # must not be misread as the amount column.
                if col_name == "amount" and any(kw in text for kw in rate_keywords):
                    continue
                for keyword in keywords:
                    if keyword in text:
                        columns[col_name] = col_idx
                        break
        # Resolve the rate column: prefer the candidate closest to the amount
        # column, since the amount is computed from that rate.
        if rate_candidates:
            amount_col = columns.get("amount")
            if amount_col is not None:
                columns["rate"] = min(
                    rate_candidates, key=lambda c: abs(c - amount_col)
                )
            else:
                columns["rate"] = rate_candidates[0]
        # The spec requires three or more header keyword matches.
        if len(columns) < 3:
            continue
        return _find_description_column(ws, HeaderInfo(row=row_idx, columns=columns))
    return None


def find_header(ws: Worksheet) -> HeaderInfo | None:
    """Locate the header row and column mapping for a worksheet."""
    return _match_header_row(ws)


def _abstract_sort_key(name: str) -> int:
    """Prefer a sheet whose name contains ABSTRACT; ties resolve by sheet order."""
    if "ABSTRACT" in name.upper():
        return 0
    return 1


def score_sheets(wb: Workbook) -> list[SheetCandidate]:
    """Score every sheet and return candidates sorted best first."""
    candidates: list[SheetCandidate] = []
    for name in wb.sheetnames:
        ws = wb[name]
        header = find_header(ws)
        if header is None:
            continue
        priced_count = _count_priced_rows(ws, header)
        has_ref_error = _sheet_has_ref_error(ws)
        is_hidden = ws.sheet_state == "hidden"
        has_code = "code" in header.columns
        score = priced_count
        reasons: list[str] = []
        if priced_count:
            reasons.append(f"{priced_count} priced rows")
        if has_code:
            score += 10
            reasons.append("code column")
        if is_hidden:
            score -= 50
            reasons.append("hidden")
        if has_ref_error:
            score -= 100
            reasons.append("#REF!")
        reason = ", ".join(reasons) if reasons else "header only"
        candidates.append(
            SheetCandidate(
                name=name,
                score=score,
                reason=reason,
                is_hidden=is_hidden,
                has_ref_error=has_ref_error,
            )
        )
    candidates.sort(key=lambda c: (-c.score, _abstract_sort_key(c.name)))
    if candidates:
        top = candidates[0].score
        seen_top = 0
        for c in candidates:
            if c.score == top:
                seen_top += 1
                if seen_top > 1:
                    break
        if seen_top > 1:
            for c in candidates:
                if c.score == top:
                    c.tied = True
    return candidates


def code_text(cell: Cell | None) -> tuple[str, bool]:
    """Render a code cell the way the estimator typed it.

    Excel stores 16.50 as the float 16.5. The only surviving evidence of the
    trailing zero is the cell's number_format, so numeric cells are formatted
    through that string. String cells are returned stripped. When the format is
    General the trailing zero is unrecoverable and the code is marked ambiguous.
    """
    if cell is None or cell.value is None:
        return "", False
    if isinstance(cell.value, str):
        return cell.value.strip(), False
    if not isinstance(cell.value, (int, float)):
        return str(cell.value).strip(), False

    fmt = (cell.number_format or "General").lower()
    if fmt == "general":
        return str(cell.value), True

    # openpyxl's format string is close enough to Excel's for simple numeric codes.
    formatted = _format_number(cell.value, fmt)
    return formatted, False


def _format_number(value: float, fmt: str) -> str:
    """Best-effort format a number using an Excel number_format string."""
    # Strip colour and locale brackets so Python can parse the decimals part.
    cleaned = re.sub(r"\[[^\]]+\]", "", fmt)
    cleaned = cleaned.replace("$", "").replace(",", "")
    decimals = cleaned.count("0") + cleaned.count("#")
    # Limit to the fractional part only: count after the decimal point.
    if "." in cleaned:
        frac = cleaned.split(".")[-1]
        frac_digits = len([c for c in frac if c in "0#"])
        return f"{value:.{frac_digits}f}"
    return str(int(value))


def _is_stop_row(values: list[Any]) -> bool:
    """Return True if any cell in the row matches a footer/stop pattern."""
    for value in values:
        if not isinstance(value, str):
            continue
        text = value.strip()
        for pattern in _STOP_PATTERNS:
            if pattern.search(text):
                return True
    return False


def _as_number(value: Any) -> float | None:
    """Return a numeric value, treating empty/error cells as None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        if value.strip() == "":
            return None
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None


def _row_values(ws: Worksheet, row: int, columns: dict[str, int]) -> dict[str, Any]:
    """Read the mapped columns for a single row."""
    result: dict[str, Any] = {}
    for name, col in columns.items():
        cell = ws.cell(row=row, column=col)
        result[name] = cell.value
    return result


def _classify_row(
    code: str | None,
    description: str | None,
    qty: float | None,
    rate: float | None,
    amount: float | None,
) -> RowKind:
    """Classify a single BOQ row by the presence of code/qty/rate."""
    has_code = bool(code)
    has_qty = qty is not None
    has_rate = rate is not None
    has_description = bool(description)

    if has_qty and has_rate:
        if has_code:
            return RowKind.PRICED
        return RowKind.CONTINUATION
    if has_code and has_description and not has_qty and not has_rate:
        return RowKind.HEADING
    if has_description and not has_code and not has_qty and not has_rate:
        return RowKind.NOTE
    if not has_code and not has_description and not has_qty and not has_rate:
        # Blank row; treat as note-like so extraction continues but is ignored.
        return RowKind.NOTE
    if has_code and not has_description and not has_qty and not has_rate:
        return RowKind.NOTE
    return RowKind.UNPARSEABLE


def extract_rows(ws: Worksheet, header: HeaderInfo) -> list[BoqRow]:
    """Extract and classify rows from just below the header down to a stop row."""
    rows: list[BoqRow] = []
    columns = header.columns
    code_col = columns.get("code")
    desc_col = columns.get("description")
    qty_col = columns.get("qty")
    unit_col = columns.get("unit")
    rate_col = columns.get("rate")
    amount_col = columns.get("amount")

    for row_idx in range(header.row + 1, ws.max_row + 1):
        values = _row_values(ws, row_idx, columns)
        if _is_stop_row(list(values.values())):
            break

        raw_code = values.get("code")
        code_cell = ws.cell(row=row_idx, column=code_col) if code_col else None
        code, ambiguous = code_text(code_cell)

        description = values.get("description")
        if isinstance(description, str):
            description = description.strip() or None

        qty = _as_number(values.get("qty"))
        unit = values.get("unit")
        if isinstance(unit, str):
            unit = unit.strip() or None
        rate = _as_number(values.get("rate"))
        amount = _as_number(values.get("amount"))

        kind = _classify_row(code, description, qty, rate, amount)
        rows.append(
            BoqRow(
                excel_row=row_idx,
                code=code,
                code_ambiguous=ambiguous,
                description=description,
                qty=qty,
                unit=unit,
                rate=rate,
                amount=amount,
                kind=kind,
            )
        )
    return rows


def find_stated_total(ws: Worksheet, header: HeaderInfo, rows: list[BoqRow]) -> float | None:
    """Return the first labelled total found just below the last parsed row."""
    if not rows:
        return None
    amount_col = header.columns.get("amount")
    if amount_col is None:
        return None

    last_row = rows[-1].excel_row
    for row_idx in range(last_row, min(last_row + 12, ws.max_row + 1)):
        values = [ws.cell(row=row_idx, column=c).value for c in range(1, ws.max_column + 1)]
        labelled = any(
            isinstance(v, str) and _TOTAL_LABEL_RE.search(v)
            for v in values
        )
        if not labelled:
            continue
        amount = _as_number(ws.cell(row=row_idx, column=amount_col).value)
        if amount is not None:
            return amount
    return None


def detect_edition(ws: Worksheet, header: HeaderInfo | None = None) -> Edition:
    """Detect DSR year, cost-index percentage and rebate from title and headers."""
    year: int | None = None
    year_evidence: str | None = None
    index_pct: float | None = None
    rebate_pct: float | None = None

    search_rows: list[tuple[int, int, int, int]] = []
    if header:
        search_rows.append((1, min(header.row + 1, ws.max_row + 1), 1, ws.max_column + 1))
    else:
        search_rows.append((1, min(16, ws.max_row + 1), 1, ws.max_column + 1))

    for min_row, max_row, min_col, max_col in search_rows:
        for row_idx in range(min_row, max_row):
            for col_idx in range(min_col, max_col):
                cell = ws.cell(row=row_idx, column=col_idx)
                text = _visible_text(cell)
                if not text:
                    continue
                if year is None:
                    m = _DSR_YEAR_RE.search(text)
                    if m:
                        year = int(m.group(1))
                        year_evidence = text.strip()
                    elif "DSR" in text.upper():
                        m = _DSR_YEAR_ANYWHERE_RE.search(text)
                        if m:
                            year = int(m.group(1))
                            year_evidence = text.strip()
                if index_pct is None:
                    m = _INDEX_PCT_RE.search(text)
                    if m:
                        index_pct = float(m.group(1))
                if rebate_pct is None:
                    m = _REBATE_PCT_RE.search(text)
                    if m:
                        rebate_pct = float(m.group(1))

    return Edition(
        year=year,
        index_pct=index_pct,
        rebate_pct=rebate_pct,
        year_evidence=year_evidence,
    )
