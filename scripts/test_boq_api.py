"""Verify the BOQ API endpoints against the two golden workbooks."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

ROOT = Path(__file__).resolve().parent.parent
CULVERT = ROOT.parent / "dsr" / "bridge_drawings" / "sample" / "ESTIMATE 2 Nos Culvert.xlsx"
QUICKBOQ = ROOT.parent / "dsr" / "quickboq_research" / "samples" / "sample_boq.xlsx"


def _upload(path: Path):
    with open(path, "rb") as f:
        r = client.post("/api/boq/inspect", files={"file": (path.name, f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    r.raise_for_status()
    return r.json()


def test_culvert_inspect():
    data = _upload(CULVERT)
    assert data["proposed"] == "Abstract"
    names = [s["name"] for s in data["sheets"]]
    assert "Abstract" in names
    assert "New Abstract" in names
    assert data["edition"]["year"] == 2016
    assert data["edition"]["index_pct"] == 18.0
    assert data["edition"]["rebate_pct"] == 9.5
    assert data["header"]["row"] == 3
    assert data["header"]["columns"]["description"] == 3
    print("culvert inspect ok:", data["proposed"], data["edition"], data["name_of_work"])


def test_culvert_check():
    data = _upload(CULVERT)
    r = client.post("/api/boq/check", json={"token": data["token"]})
    r.raise_for_status()
    result = r.json()
    priced_or_cont = [row for row in result["rows"] if row["kind"] in ("PRICED", "CONTINUATION")]
    assert len(priced_or_cont) == 34, f"expected 34 priced/continuation rows, got {len(priced_or_cont)}"
    assert result["rates_checked"] is False
    assert result["edition"]["year"] == 2016
    variance = [f for f in result["rows"] for f in f["findings"] if f["check"] == "rate-variance"]
    assert len(variance) == 0, f"unexpected rate-variance findings: {variance}"
    row36 = next((row for row in result["rows"] if row["excel_row"] == 36), None)
    assert row36 is not None and row36["code"] == "16.50", f"row 36 code {row36}"
    print(f"culvert check ok: {len(priced_or_cont)} priced/continuation, rates_checked={result['rates_checked']}")


def test_quickboq_inspect():
    data = _upload(QUICKBOQ)
    assert data["proposed"] == "Abstract of Cost"
    assert data["edition"]["year"] is None
    assert data["header"]["row"] == 5
    assert data["header"]["columns"]["unit"] == 4
    assert data["header"]["columns"]["qty"] == 5
    print("quickboq inspect ok:", data["proposed"], data["edition"])


def test_quickboq_check_2023():
    data = _upload(QUICKBOQ)
    r = client.post("/api/boq/check", json={"token": data["token"], "edition_year": 2023})
    r.raise_for_status()
    result = r.json()
    priced_or_cont = [row for row in result["rows"] if row["kind"] in ("PRICED", "CONTINUATION")]
    assert len(priced_or_cont) == 14, f"expected 14 priced/continuation rows, got {len(priced_or_cont)}"
    assert result["rates_checked"] is True
    findings = [f for f in result["rows"] for f in f["findings"] if f["severity"] == "finding"]
    assert len(findings) == 0, f"expected zero findings, got {findings}"
    print(f"quickboq check ok: {len(priced_or_cont)} priced/continuation, rates_checked={result['rates_checked']}, findings=0")


if __name__ == "__main__":
    test_culvert_inspect()
    test_culvert_check()
    test_quickboq_inspect()
    test_quickboq_check_2023()
    print("all boq api tests passed")
