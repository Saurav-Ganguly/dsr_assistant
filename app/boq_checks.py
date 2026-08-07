"""Deterministic checks for a parsed BOQ against the printed DSR schedule."""

from dataclasses import dataclass, field
import re
import string

from . import tools, retrieval
from .boq_parse import BoqRow, Edition, RowKind


_FILLERS = {
    "providing", "laying", "position", "including", "etc", "all", "work", "works",
    "complete", "as", "per", "the", "of", "in", "and", "or", "with", "for", "a",
    "an", "to", "at", "by", "on",
}

_DESCRIPTION_SCORE_THRESHOLD = 0.35
_RELATIVE_TOLERANCE = 0.005
_ABSOLUTE_FLOOR = 0.01

# Comparing a quoted rate against the book tolerates 0.5%, because the published
# figure is itself rounded. Multiplication is exact, so the only slack it needs is
# for the estimator rounding the product: observed gaps on real estimates run to a
# couple of rupees, while 0.5% would absorb Rs 3,634 on a Rs 7 lakh row.
_ARITHMETIC_TOLERANCE = 0.0005
_ARITHMETIC_FLOOR = 10.0

_NOMINAL_TO_GRADE = {
    (1, 4, 8): "M7.5",
    (1, 3, 6): "M10",
    (1, 2, 4): "M15",
    (1, 1.5, 3): "M20",
    (1, 1, 2): "M25",
}


@dataclass
class Finding:
    excel_row: int | None
    code: str | None
    check: str
    severity: str
    message: str
    detail: dict


def _normalise_unit(unit: str | None) -> str | None:
    """Return a comparable form of a unit string."""
    if unit is None:
        return None
    text = unit.strip().lower().rstrip(".")
    if text in ("metre", "mtr", "meter"):
        return "metre"
    if text in ("each", "no", "nos", "number"):
        return "each"
    if text == "mt":
        return "mt"
    if text in ("job", "per job"):
        return "job"
    if text in ("hour", "hours", "hr", "hrs"):
        return "hours"
    if text == "sqmtr":
        return "sqm"
    if text == "cumtr":
        return "cum"
    return text


def _close(
    a: float | None,
    b: float | None,
    relative: float = _RELATIVE_TOLERANCE,
    floor: float = _ABSOLUTE_FLOOR,
) -> bool:
    """Compare two numbers with a relative tolerance plus an absolute floor."""
    if a is None or b is None:
        return False
    diff = abs(a - b)
    if diff < floor:
        return True
    return diff <= relative * max(abs(a), abs(b), 1.0)


def _significant_words(text: str | None) -> set[str]:
    """Lowercase significant words from a description, stripped of punctuation."""
    if not text:
        return set()
    text = text.translate(str.maketrans("", "", string.punctuation))
    return {w for w in text.lower().split() if w and w not in _FILLERS}


def _description_score(boq: str | None, schedule: str | None) -> float:
    """Overlap score between two descriptions based on shared significant words."""
    boq_words = _significant_words(boq)
    schedule_words = _significant_words(schedule)
    if not boq_words or not schedule_words:
        return 0.0
    shared = boq_words & schedule_words
    shorter = min(len(boq_words), len(schedule_words))
    return len(shared) / shorter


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


def _row_finding(row: BoqRow, check: str, severity: str, message: str, detail: dict) -> Finding:
    return Finding(
        excel_row=row.excel_row,
        code=row.code,
        check=check,
        severity=severity,
        message=message,
        detail=detail,
    )


def _check_unresolvable(row: BoqRow) -> Finding | None:
    if not is_resolvable_code(row.code):
        return _row_finding(
            row,
            "unresolvable-code",
            "info",
            "Code is blank, A/R, M/R or composite; row needs its own rate analysis.",
            {"code": row.code},
        )
    return None


def _check_unknown(row: BoqRow, item: dict | None, edition: Edition) -> Finding | None:
    if edition.year != 2023:
        return None
    if item is not None and "error" not in item:
        return None
    return _row_finding(
        row,
        "unknown-code",
        "finding",
        f"Code {row.code} is not present in the DSR 2023 schedule.",
        {"code": row.code},
    )


def _check_heading_priced(row: BoqRow, item: dict | None) -> Finding | None:
    if item is None or "error" in item:
        return None
    rate = item.get("rate")
    if rate is None or rate == 0:
        return _row_finding(
            row,
            "heading-priced",
            "finding",
            f"Code {row.code} is a zero-rated heading and should not be priced.",
            {"schedule_rate": rate},
        )
    return None


def _check_quarantined(row: BoqRow) -> Finding | None:
    if not row.code or row.code not in retrieval.quarantined():
        return None
    return _row_finding(
        row,
        "quarantined-code",
        "finding",
        f"Code {row.code} is quarantined because its stored rate is not a schedule rate.",
        {"code": row.code},
    )


def _check_description_mismatch(row: BoqRow, item: dict | None) -> Finding | None:
    if item is None or "error" in item:
        return None
    schedule = item.get("full_description") or item.get("description")
    score = _description_score(row.description, schedule)
    if score < _DESCRIPTION_SCORE_THRESHOLD:
        return _row_finding(
            row,
            "description-mismatch",
            "info",
            f"BOQ and schedule descriptions for {row.code} differ; review to confirm intent.",
            {
                "code": row.code,
                "description_score": round(score, 4),
                "boq_description": row.description,
                "schedule_description": schedule,
            },
        )
    return None


def _check_unit_mismatch(row: BoqRow, item: dict | None) -> Finding | None:
    if item is None or "error" in item:
        return None
    boq_unit = _normalise_unit(row.unit)
    schedule_unit = _normalise_unit(item.get("unit"))
    if boq_unit is None or schedule_unit is None:
        return None
    if boq_unit == schedule_unit:
        return None
    return _row_finding(
        row,
        "unit-mismatch",
        "finding",
        f"BOQ unit {row.unit!r} does not match the schedule unit {item['unit']!r} for {row.code}.",
        {
            "code": row.code,
            "boq_unit": row.unit,
            "schedule_unit": item.get("unit"),
            "normalised_boq_unit": boq_unit,
            "normalised_schedule_unit": schedule_unit,
        },
    )


def _check_rate_variance(row: BoqRow, item: dict | None, edition: Edition) -> Finding | None:
    if edition.year != 2023:
        return None
    if item is None or "error" in item:
        return None
    if item.get("rate_kind") == "percent":
        return None
    schedule_rate = item.get("rate")
    if schedule_rate is None or row.rate is None:
        return None
    if _close(row.rate, schedule_rate):
        return None
    diff = row.rate - schedule_rate
    pct = 100.0 * diff / schedule_rate if schedule_rate else None
    return _row_finding(
        row,
        "rate-variance",
        "finding",
        f"BOQ rate Rs {row.rate:,.2f} differs from the DSR 2023 rate Rs {schedule_rate:,.2f} for {row.code}.",
        {
            "code": row.code,
            "boq_rate": row.rate,
            "schedule_rate": schedule_rate,
            "difference": round(diff, 2),
            "percent_variance": round(pct, 2) if pct is not None else None,
        },
    )


def _check_percent_rate(row: BoqRow, item: dict | None) -> Finding | None:
    if item is None or "error" in item:
        return None
    if item.get("rate_kind") != "percent":
        return None
    if row.rate is None:
        return None
    schedule_figure = item.get("rate")
    return _row_finding(
        row,
        "percent-rate",
        "finding",
        f"Code {row.code} is priced at {schedule_figure:g}% per metre of depth, uplift on the respective item rates, "
        f"but this BOQ row quotes it as a rupee rate of Rs {row.rate:,.2f}.",
        {
            "code": row.code,
            "quoted_rate": row.rate,
            "schedule_figure": schedule_figure,
            "rate_kind": item.get("rate_kind"),
        },
    )


def _extract_nominal_mix(description: str | None) -> tuple[float, ...] | None:
    """Return the parts of a ratio like '1:4:8' or '1:1.5:3', or None."""
    if not description:
        return None
    match = re.search(r"\b(\d+(?:\.\d+)?):(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)\b", description)
    if match:
        return tuple(float(g) for g in match.groups())
    return None


def _extract_design_grade(description: str | None) -> str | None:
    """Return the grade from 'M-15', 'M15' or 'M 15', or None."""
    if not description:
        return None
    match = re.search(r"\bM\s*-?\s*(\d+(?:\.\d+)?)\b", description, re.IGNORECASE)
    if match:
        return f"M{match.group(1)}"
    return None


def _check_mix_grade_contradiction(row: BoqRow) -> Finding | None:
    """Flag a nominal mix ratio that contradicts the stated design grade."""
    if not row.description:
        return None
    mix = _extract_nominal_mix(row.description)
    grade = _extract_design_grade(row.description)
    if mix is None or grade is None:
        return None
    expected = _NOMINAL_TO_GRADE.get(mix)
    if expected is None:
        return None
    if grade == expected:
        return None
    return _row_finding(
        row,
        "mix-grade-mismatch",
        "info",
        f"Nominal mix {':'.join(str(p) for p in mix)} is conventionally {expected}, but the row states {grade}.",
        {
            "code": row.code,
            "nominal_mix": ":".join(str(p) for p in mix),
            "stated_grade": grade,
            "expected_grade": expected,
        },
    )


def _check_arithmetic(row: BoqRow) -> Finding | None:
    if row.qty is None or row.rate is None or row.amount is None:
        return None
    if _close(row.amount, row.qty * row.rate, _ARITHMETIC_TOLERANCE, _ARITHMETIC_FLOOR):
        return None
    return _row_finding(
        row,
        "arithmetic",
        "finding",
        f"Amount Rs {row.amount:,.2f} does not equal quantity {row.qty} x rate {row.rate} for {row.code}.",
        {
            "code": row.code,
            "qty": row.qty,
            "rate": row.rate,
            "amount": row.amount,
            "computed_amount": round(row.qty * row.rate, 2),
        },
    )


def check_rows(rows: list[BoqRow], edition: Edition) -> list[Finding]:
    """Run every per-row check against the priced and continuation rows."""
    findings: list[Finding] = []
    for row in rows:
        if row.kind not in (RowKind.PRICED, RowKind.CONTINUATION):
            continue

        # Arithmetic needs nothing from the schedule, so it runs before the checks
        # that stop a row. A/R rows are priced by the estimator's own analysis and
        # have no schedule to check against, which makes their multiplication the
        # only handle there is on them.
        finding = _check_arithmetic(row)
        if finding:
            findings.append(finding)

        finding = _check_mix_grade_contradiction(row)
        if finding:
            findings.append(finding)

        finding = _check_unresolvable(row)
        if finding:
            findings.append(finding)
            continue

        item = tools.get_item(row.code) if row.code else None

        finding = _check_unknown(row, item, edition)
        if finding:
            findings.append(finding)
            continue

        finding = _check_heading_priced(row, item)
        if finding:
            findings.append(finding)
            continue

        finding = _check_quarantined(row)
        if finding:
            findings.append(finding)
            continue

        finding = _check_description_mismatch(row, item)
        if finding:
            findings.append(finding)

        finding = _check_unit_mismatch(row, item)
        if finding:
            findings.append(finding)

        finding = _check_rate_variance(row, item, edition)
        if finding:
            findings.append(finding)

        finding = _check_percent_rate(row, item)
        if finding:
            findings.append(finding)

    return findings


def _priced_rows_for_code(rows: list[BoqRow], code: str) -> list[int]:
    """Excel row numbers of priced/continuation rows carrying a resolvable code."""
    return [
        row.excel_row
        for row in rows
        if row.kind in (RowKind.PRICED, RowKind.CONTINUATION)
        and row.code == code
    ]


def _duplicate_code_findings(rows: list[BoqRow]) -> list[Finding]:
    """Report resolvable codes that appear on more than one priced row."""
    seen: dict[str, int] = {}
    for row in rows:
        if row.kind not in (RowKind.PRICED, RowKind.CONTINUATION):
            continue
        if not is_resolvable_code(row.code) or not row.code:
            continue
        seen[row.code] = seen.get(row.code, 0) + 1

    findings: list[Finding] = []
    for code, count in seen.items():
        if count <= 1:
            continue
        excel_rows = _priced_rows_for_code(rows, code)
        findings.append(
            Finding(
                excel_row=None,
                code=code,
                check="duplicate-code",
                severity="finding",
                message=f"Code {code} appears on {count} priced rows.",
                detail={"code": code, "appearances": count, "rows": excel_rows},
            )
        )
    return findings


def _total_mismatch_finding(rows: list[BoqRow], stated_total: float) -> Finding | None:
    """Compare the stated total against the sum of priced/continuation row amounts."""
    total = sum(
        row.amount or 0.0
        for row in rows
        if row.kind in (RowKind.PRICED, RowKind.CONTINUATION)
    )
    if _close(stated_total, total):
        return None
    return Finding(
        excel_row=None,
        code=None,
        check="total-mismatch",
        severity="finding",
        message=f"Stated total Rs {stated_total:,.2f} does not equal the sum of row amounts Rs {total:,.2f}.",
        detail={"stated_total": stated_total, "computed_total": round(total, 2)},
    )


def check_sheet(rows: list[BoqRow], stated_total: float | None = None) -> list[Finding]:
    """Run sheet-level checks for duplicate codes and total mismatch."""
    findings = _duplicate_code_findings(rows)
    if stated_total is not None:
        finding = _total_mismatch_finding(rows, stated_total)
        if finding:
            findings.append(finding)
    return findings
