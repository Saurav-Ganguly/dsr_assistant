"""FastAPI router for BOQ upload, inspect and check."""

import re
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.boq_checks import Finding, check_rows, check_sheet, is_resolvable_code
from app.boq_parse import (
    BoqRow,
    DsrAssessment,
    Edition,
    HeaderInfo,
    RowKind,
    assess_dsr,
    detect_edition,
    extract_rows,
    find_header,
    find_stated_total,
    open_workbook,
    score_sheets,
)

router = APIRouter(prefix="/api/boq")

# Parsed upload cache, keyed by opaque token. Single-user, in-memory, no expiry.
_uploads: dict[str, dict] = {}


class CheckRequest(BaseModel):
    token: str
    sheet: str | None = None
    edition_year: int | None = None
    treat_as_dsr: bool | None = None


_XLSX_SUFFIX = ".xlsx"
_NAME_OF_WORK_MIN_LEN = 15


def _is_xlsx(filename: str | None) -> bool:
    return bool(filename and filename.lower().endswith(_XLSX_SUFFIX))


def _save_upload(file: UploadFile) -> Path:
    """Persist the uploaded bytes to a temporary file and return its path."""
    data = file.file.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=_XLSX_SUFFIX) as tmp:
        tmp.write(data)
        return Path(tmp.name)


_INSTRUCTION_CUES = (
    "auto-link",
    "auto link",
    "edit only",
    "do not edit",
    "light-yellow",
    "light yellow",
)


_RE_LEADING_NOTE = re.compile(r"^note\s*:", re.IGNORECASE)


def _looks_like_instruction(text: str) -> bool:
    """True for cells that tell the estimator how to fill the sheet."""
    lower = text.lower()
    if _RE_LEADING_NOTE.search(text):
        return True
    return any(cue in lower for cue in _INSTRUCTION_CUES)


def _name_of_work(ws, header_row: int) -> str | None:
    """Longest text cell above the header row, ignoring estimator instructions.

    Taking the first long cell instead returns the sheet title "ABSTRACT OF COST",
    which is identical on every sheet. The name of work is what tells a visible
    sheet apart from a hidden one belonging to a different job, so it must be the
    longest line, not the topmost.
    """
    texts = [
        str(ws.cell(row=r, column=c).value).strip()
        for r in range(1, header_row)
        for c in range(1, ws.max_column + 1)
        if ws.cell(row=r, column=c).value is not None
    ]
    candidates = [t for t in texts if not _looks_like_instruction(t)]
    longest = max(candidates, key=len, default="")
    if len(longest) < _NAME_OF_WORK_MIN_LEN:
        return None
    return re.sub(r"^name\s+of\s+work\s*:?-?\s*", "", longest, flags=re.IGNORECASE)


def _edition_dict(edition: Edition) -> dict:
    return {
        "year": edition.year,
        "index_pct": edition.index_pct,
        "rebate_pct": edition.rebate_pct,
        "year_evidence": edition.year_evidence,
    }


def _assessment_dict(assessment: DsrAssessment) -> dict:
    return {
        "looks_like_dsr": assessment.looks_like_dsr,
        "well_formed": assessment.well_formed,
        "priced": assessment.priced,
        "schedule_hits": assessment.schedule_hits,
        "reason": assessment.reason,
    }


_PRICED_KINDS = (RowKind.PRICED, RowKind.CONTINUATION)


def _priced_rows(rows: list[BoqRow]) -> list[BoqRow]:
    """The rows that carry a quantity and a rate, so the rows a check applies to.

    A CONTINUATION row is priced too: it just inherits its code from the heading
    above. Counting only PRICED disagrees with the sheet score's own count.
    """
    return [row for row in rows if row.kind in _PRICED_KINDS]


def _sheet_info(name: str, score: int, reason: str, hidden: bool, ref_error: bool, rows: int, tied: bool = False) -> dict:
    return {
        "name": name,
        "score": score,
        "reason": reason,
        "hidden": hidden,
        "ref_error": ref_error,
        "rows": rows,
        "tied": tied,
    }


def _finding_dict(finding: Finding) -> dict:
    return {
        "excel_row": finding.excel_row,
        "code": finding.code,
        "check": finding.check,
        "severity": finding.severity,
        "message": finding.message,
        "detail": finding.detail,
    }


def _row_response(row: BoqRow, findings: list[Finding]) -> dict:
    return {
        "excel_row": row.excel_row,
        "code": row.code,
        "code_ambiguous": row.code_ambiguous,
        "description": row.description,
        "qty": row.qty,
        "unit": row.unit,
        "rate": row.rate,
        "amount": row.amount,
        "kind": row.kind.value,
        "findings": [_finding_dict(f) for f in findings],
    }


@router.post("/inspect")
async def inspect(file: UploadFile = File(...)):
    if not _is_xlsx(file.filename):
        raise HTTPException(
            status_code=400,
            detail=".xls files are not supported. Please re-save the file as .xlsx and upload again.",
        )

    path = _save_upload(file)
    wb = open_workbook(path)

    token = uuid.uuid4().hex
    candidates = score_sheets(wb)
    proposed = candidates[0].name if candidates else None

    _uploads[token] = {
        "path": str(path),
        "wb": wb,
        "filename": file.filename,
        "proposed": proposed,
    }

    header_info: HeaderInfo | None = None
    edition = Edition(year=None, index_pct=None, rebate_pct=None)
    rows_total = 0
    name_of_work: str | None = None
    sheets: list[dict] = []
    assessment: DsrAssessment | None = None

    if candidates:
        for candidate in candidates:
            ws = wb[candidate.name]
            header = find_header(ws)
            priced_count = len(_priced_rows(extract_rows(ws, header))) if header else 0
            sheets.append(
                _sheet_info(
                    candidate.name,
                    candidate.score,
                    candidate.reason,
                    candidate.is_hidden,
                    candidate.has_ref_error,
                    priced_count,
                    candidate.tied,
                )
            )
            if candidate.name == proposed:
                header_info = header
                edition = detect_edition(ws, header)
                if header:
                    rows_total = len(extract_rows(ws, header))
                    name_of_work = _name_of_work(ws, header.row)
                    assessment = assess_dsr(extract_rows(ws, header))
    else:
        # No sheet scored: return every sheet name so the UI can still show the dropdown.
        for name in wb.sheetnames:
            ws = wb[name]
            sheets.append(
                _sheet_info(
                    name,
                    0,
                    "no header found",
                    ws.sheet_state == "hidden",
                    False,
                    0,
                )
            )

    return {
        "token": token,
        "filename": file.filename,
        "sheets": sheets,
        "proposed": proposed,
        "header": {"row": header_info.row, "columns": header_info.columns} if header_info else None,
        "edition": _edition_dict(edition),
        "assessment": _assessment_dict(assessment) if assessment else None,
        "name_of_work": name_of_work,
        "rows_total": rows_total,
    }


@router.post("/check")
async def check(req: CheckRequest):
    upload = _uploads.get(req.token)
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")

    wb = upload["wb"]
    sheet_name = req.sheet or upload.get("proposed")
    if not sheet_name:
        raise HTTPException(status_code=400, detail="No sheet selected")

    if sheet_name not in wb.sheetnames:
        raise HTTPException(status_code=404, detail=f"Sheet '{sheet_name}' not found")

    ws = wb[sheet_name]
    header = find_header(ws)
    detected = detect_edition(ws, header)

    if req.edition_year is not None:
        effective = Edition(
            year=req.edition_year,
            index_pct=detected.index_pct,
            rebate_pct=detected.rebate_pct,
        )
    else:
        effective = detected

    rows: list[BoqRow] = []
    stated_total: float | None = None
    assessment: DsrAssessment | None = None
    if header:
        rows = extract_rows(ws, header)
        stated_total = find_stated_total(ws, header, rows)
        assessment = assess_dsr(rows)

    looks_like_dsr = assessment.looks_like_dsr if assessment else False
    if req.treat_as_dsr is not None:
        looks_like_dsr = req.treat_as_dsr

    row_findings: dict[int, list[Finding]] = {}
    for finding in check_rows(rows, effective, looks_like_dsr=looks_like_dsr):
        row_findings.setdefault(finding.excel_row, []).append(finding)

    sheet_findings = check_sheet(rows, stated_total)

    response_rows = [_row_response(row, row_findings.get(row.excel_row, [])) for row in rows]

    # Headings and notes are not rows anyone quoted a rate for, so counting them
    # as "unchecked" would report work the app never had to do.
    priced = _priced_rows(rows)
    checked = sum(1 for row in priced if is_resolvable_code(row.code))
    unchecked = len(priced) - checked
    all_findings = [
        f for row in rows for f in row_findings.get(row.excel_row, [])
    ] + sheet_findings
    finding_count = sum(1 for f in all_findings if f.severity == "finding")

    rates_checked = looks_like_dsr and effective.year == 2023
    schedule_checked = looks_like_dsr and effective.year == 2023

    return {
        "sheet": sheet_name,
        "edition": _edition_dict(effective),
        "assessment": _assessment_dict(assessment) if assessment else None,
        "rates_checked": rates_checked,
        "schedule_checked": schedule_checked,
        "stated_total": stated_total,
        "rows": response_rows,
        "sheet_findings": [_finding_dict(f) for f in sheet_findings],
        "summary": {
            "rows": len(priced),
            "checked": checked,
            "unchecked": unchecked,
            "findings": finding_count,
        },
    }
