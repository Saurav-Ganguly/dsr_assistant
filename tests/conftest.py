"""Shared fixtures: the sample estimates live in the sibling dsr/ project."""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import config  # noqa: E402

CORPUS = os.path.join(config.DSR_ROOT, "")

BOOKS = {
    "culvert": "bridge_drawings/sample/ESTIMATE 2 Nos Culvert.xlsx",
    "eidgah": "bridge_drawings/ESTIMATE_Eidgah_Bridge.xlsx",
    "culvert_boq": "bridge_drawings/boq for culvert bridge.xlsx",
    "non_dsr": "buildestimateai_research/samples/boq_export.xlsx",
    "quickboq": "quickboq_research/samples/sample_boq.xlsx",
}


def book_path(key):
    """Absolute path to a sample workbook, or skip if the corpus is absent."""
    path = os.path.join(config.DSR_ROOT, *BOOKS[key].split("/"))
    if not os.path.exists(path):
        pytest.skip(f"corpus workbook missing: {path}")
    return path


@pytest.fixture(scope="session")
def has_db():
    """Skip schedule-backed tests when the DSR database has not been built."""
    if not os.path.exists(config.SRC_DB) or os.path.getsize(config.SRC_DB) == 0:
        pytest.skip(f"DSR database missing or empty: {config.SRC_DB}")
    return True
