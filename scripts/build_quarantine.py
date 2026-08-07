"""Quarantine items whose stored rate is provably not a rate.

Two defect classes, both established from the source PDFs rather than from a rate
threshold (a threshold would wrongly catch legitimate cheap items such as 6.14,
"Extra for half brick masonry", at Rs 15.00/sqm):

  composite_code  - codes such as "6.9 & 6.10" that exist nowhere in the schedule.
                    They were lifted from the cement-consumption appendix, so the
                    "rate" is quintals of cement per unit: brickwork at 1.28.
  appendix_only   - real codes whose only location in either volume is a page headed
                    COEFFICIENTS FOR CEMENT CONSUMPTION. Same defect, valid code.

These rates must never be quotable, so retrieval drops them.
"""

import os
import sqlite3
import sys

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import trades  # noqa: E402

DSR_ROOT = os.path.abspath(os.path.join(ROOT, "..", "dsr"))
SRC_DB = os.path.join(DSR_ROOT, "data", "dsr_civil.db")
IDX_DB = os.path.join(ROOT, "data", "page_index.db")
VOLUMES = {
    1: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_1_Civil.pdf"),
    2: os.path.join(DSR_ROOT, "dsr", "civil", "DSR_Vol_2_Civil.pdf"),
}
APPENDIX_HEADER = "COEFFICIENTS FOR CEMENT CONSUMPTION"


def main():
    src = sqlite3.connect(SRC_DB)
    idx = sqlite3.connect(IDX_DB)

    rates = dict(src.execute("SELECT code, rate FROM dsr_items WHERE rate > 0"))
    flagged = {}

    for code in rates:
        if "&" in code:
            flagged[code] = "composite_code"

    appendix = {}
    for vol, path in VOLUMES.items():
        doc = fitz.open(path)
        appendix[vol] = {
            p for p in range(doc.page_count) if APPENDIX_HEADER in doc[p].get_text()
        }
        doc.close()
        print(f"volume {vol}: {len(appendix[vol])} cement-consumption pages")

    for code, vol, page in idx.execute(
        "SELECT code, volume, page FROM item_pages WHERE trade = ?", (trades.DEFAULT,)
    ):
        if code in rates and page in appendix[vol] and code not in flagged:
            flagged[code] = "appendix_only"

    idx.execute("DROP TABLE IF EXISTS quarantine")
    idx.execute("CREATE TABLE quarantine (code TEXT PRIMARY KEY, reason TEXT)")
    idx.executemany("INSERT INTO quarantine VALUES (?,?)", sorted(flagged.items()))
    idx.commit()

    print(f"\nquarantined {len(flagged)} priced items:")
    for code, reason in sorted(flagged.items()):
        print(f"  {code:<20} {rates[code]:>10.2f}  {reason}")
    idx.close()
    src.close()


if __name__ == "__main__":
    main()
