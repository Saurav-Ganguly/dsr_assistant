"""Static checks for trade-aware source labelling in the web interface.

These tests read the served files and exercise the API contract without driving a
browser. The bug they guard against: the interface used to label every source page
as CPWD DSR 2023 Civil even when it was showing an E&M or horticulture page.
"""

import pytest
from fastapi.testclient import TestClient

from app import main

HTML = "web/index.html"


@pytest.fixture
def client():
    return TestClient(main.app)


def _index_html():
    with open(HTML, encoding="utf-8") as f:
        return f.read()


def test_api_source_enm_returns_trade_fields_and_2025(client, has_db):
    r = client.get("/api/source/5.3?trade=enm")
    assert r.status_code == 200
    data = r.json()
    assert data["trade"] == "enm"
    assert data["trade_label"] == "Electrical and Mechanical"
    assert data["edition"] == "2025"


def test_api_source_default_civil_is_2023_and_label_civil(client, has_db):
    r = client.get("/api/source/6.4.1")
    assert r.status_code == 200
    data = r.json()
    assert data["edition"] == "2023"
    assert data["trade_label"] == "Civil"


def test_index_html_does_not_hardcode_civil_2023_caption():
    assert "CPWD DSR 2023 Civil" not in _index_html()


def test_index_html_links_include_trade_attribute():
    assert "data-trade" in _index_html()


def test_index_html_source_fetches_include_trade_query_parameter():
    html = _index_html()
    for template in ["/api/source/", "/api/page/"]:
        idx = 0
        while True:
            idx = html.find(template, idx)
            if idx == -1:
                break
            snippet = html[idx:idx + 200]
            assert "trade=" in snippet, f"{template} fetch missing trade query parameter near {snippet[:80]!r}"
            idx += len(template)
