"""HTTP surface tests for trade-aware item lookup and source pages.

These tests drive the app with fastapi.testclient.TestClient. They do not start a
server and they do not call the model.
"""

import pytest
from fastapi.testclient import TestClient

from app import agent, main


@pytest.fixture
def client():
    return TestClient(main.app)


def test_item_unique_code_returns_civil(client, has_db):
    response = client.get("/api/item/6.4.1")
    assert response.status_code == 200
    data = response.json()
    assert data["trade"] == "civil"
    assert data["edition"] == "2023"


def test_item_ambiguous_code_returns_409(client, has_db):
    response = client.get("/api/item/5.3")
    assert response.status_code == 409
    data = response.json()
    assert data["ambiguous"] is True
    assert "candidates" in data
    trades = {c["trade"] for c in data["candidates"]}
    assert trades == {"civil", "enm", "hort"}


def test_item_with_trade_param_returns_enm(client, has_db):
    response = client.get("/api/item/5.3?trade=enm")
    assert response.status_code == 200
    data = response.json()
    assert data["trade"] == "enm"
    assert data["edition"] == "2025"
    assert data["rate"] == 7080.00


def test_source_enm_and_civil_are_different_pages(client, has_db):
    enm = client.get("/api/source/5.3?trade=enm").json()
    civil = client.get("/api/source/5.3?trade=civil").json()
    assert enm["trade"] == "enm"
    assert civil["trade"] == "civil"
    assert (enm["volume"], enm["page"]) != (civil["volume"], civil["page"])


def test_page_png_enm_is_png_and_differs_from_civil(client, has_db):
    enm_png = client.get("/api/page/5.3.png?trade=enm").content
    civil_png = client.get("/api/page/5.3.png?trade=civil").content
    assert enm_png.startswith(b"\x89PNG")
    assert civil_png.startswith(b"\x89PNG")
    assert enm_png != civil_png


def test_health_reports_three_trades_with_editions(client, has_db):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert "trades" in data
    assert "items" not in data
    trade_rows = {t["trade"]: t for t in data["trades"]}
    assert set(trade_rows) == {"civil", "enm", "hort"}
    assert trade_rows["civil"]["edition"] == "2023"
    assert trade_rows["enm"]["edition"] == "2025"
    assert trade_rows["hort"]["edition"] == "2025"
    assert trade_rows["civil"]["items"] > 0
    assert trade_rows["enm"]["items"] > 0
    assert trade_rows["hort"]["items"] > 0
    assert trade_rows["civil"]["rate_analyses"] > 0
    assert trade_rows["enm"]["rate_analyses"] > 0
    assert trade_rows["hort"]["rate_analyses"] > 0


def test_system_prompt_does_not_repeat_old_claim_and_has_both_years():
    prompt = agent.SYSTEM_PROMPT
    assert "4,192 items across 29 sub-heads" not in prompt
    assert "2023" in prompt
    assert "2025" in prompt
