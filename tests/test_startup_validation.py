"""Startup validation for deployment completeness."""

import pytest
from fastapi.testclient import TestClient

from app import config, main


def test_complete_install_reports_no_missing_requirements():
    missing = config.missing_requirements()
    if missing:
        pytest.skip("deployment not complete: " + "; ".join(missing))
    assert missing == []


def test_missing_src_db_is_reported(monkeypatch):
    monkeypatch.setattr(config, "SRC_DB", "/nonexistent/data/dsr_civil.db")
    missing = config.missing_requirements()
    assert any("SRC_DB not found: /nonexistent/data/dsr_civil.db" in m for m in missing)


def test_missing_page_db_is_reported(monkeypatch):
    monkeypatch.setattr(config, "PAGE_DB", "/nonexistent/data/page_index.db")
    missing = config.missing_requirements()
    assert any("PAGE_DB not found: /nonexistent/data/page_index.db" in m for m in missing)


def test_missing_chroma_dir_is_reported(monkeypatch):
    monkeypatch.setattr(config, "CHROMA_DIR", "/nonexistent/data/chroma")
    missing = config.missing_requirements()
    assert any("CHROMA_DIR missing collection 'dsr': /nonexistent/data/chroma" in m for m in missing)


def test_empty_page_db_is_reported_as_empty_not_missing(monkeypatch, tmp_path):
    """A half-copied file and an absent one need different fixes, so say which."""
    empty_db = tmp_path / "page_index.db"
    empty_db.write_text("")
    monkeypatch.setattr(config, "PAGE_DB", str(empty_db))
    missing = config.missing_requirements()
    assert any(f"PAGE_DB is empty: {empty_db}" in m for m in missing)
    assert not any("not found" in m for m in missing)


def test_chroma_dir_without_collection_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CHROMA_DIR", str(tmp_path))
    missing = config.missing_requirements()
    assert any(f"CHROMA_DIR missing collection 'dsr': {tmp_path}" in m for m in missing)


def test_missing_web_dir_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WEB_DIR", str(tmp_path / "no_web"))
    missing = config.missing_requirements()
    assert any(f"WEB_DIR not found: {tmp_path / 'no_web'}" in m for m in missing)


def test_missing_index_html_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "WEB_DIR", str(tmp_path))
    missing = config.missing_requirements()
    assert any(f"index.html not found in WEB_DIR: {tmp_path}" in m for m in missing)


def test_missing_pdf_is_reported(monkeypatch):
    bad_path = "/nonexistent/dsr/civil/DSR_Vol_1_Civil.pdf"
    monkeypatch.setitem(config.PDFS["civil"], 1, bad_path)
    missing = config.missing_requirements()
    assert any(
        f"PDF missing for trade 'civil' volume 1: {bad_path}" in m for m in missing
    )


def test_empty_ollama_api_key_is_reported(monkeypatch):
    monkeypatch.setattr(config, "OLLAMA_API_KEY", "")
    missing = config.missing_requirements()
    assert "OLLAMA_API_KEY is not set" in missing


def test_multiple_missing_requirements_are_reported_together(monkeypatch):
    monkeypatch.setattr(config, "SRC_DB", "/nonexistent/data/dsr_civil.db")
    monkeypatch.setattr(config, "PAGE_DB", "/nonexistent/data/page_index.db")
    monkeypatch.setattr(config, "OLLAMA_API_KEY", "")
    missing = config.missing_requirements()
    assert any("SRC_DB not found" in m for m in missing)
    assert any("PAGE_DB not found" in m for m in missing)
    assert "OLLAMA_API_KEY is not set" in missing


def test_lifespan_raises_runtimeerror_with_all_missing_items(monkeypatch):
    monkeypatch.setattr(config, "SRC_DB", "/definitely/missing/dsr_root/data/dsr_civil.db")
    monkeypatch.setattr(config, "PAGE_DB", "/definitely/missing/page_index.db")
    monkeypatch.setattr(config, "CHROMA_DIR", "/definitely/missing/chroma")
    monkeypatch.setattr(config, "OLLAMA_API_KEY", "")
    monkeypatch.setitem(config.PDFS, "civil", {1: "/definitely/missing/civil.pdf"})
    monkeypatch.setitem(config.PDFS, "enm", {})
    monkeypatch.setitem(config.PDFS, "hort", {})

    with pytest.raises(RuntimeError) as exc_info:
        with TestClient(main.app):
            pass

    message = str(exc_info.value)
    assert "Deployment incomplete" in message
    assert "SRC_DB not found" in message
    assert "PAGE_DB not found" in message
    assert "CHROMA_DIR missing collection 'dsr'" in message
    assert "OLLAMA_API_KEY is not set" in message
    assert "PDF missing for trade 'civil' volume 1" in message
