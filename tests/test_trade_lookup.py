"""Trade-aware code lookup and rate checking."""

from app import boq_checks, tools
from app.boq_parse import BoqRow, Edition, RowKind


def _row(code, rate, excel_row=10, unit=None, description=None, kind=RowKind.PRICED):
    return BoqRow(
        excel_row=excel_row,
        code=code,
        description=description,
        qty=None,
        unit=unit,
        rate=rate,
        amount=None,
        kind=kind,
    )


class TestTradeAwareGetItem:
    def test_ambiguous_code_lists_candidates_with_no_top_level_rate(self, has_db):
        result = tools.get_item("5.3")
        assert result["ambiguous"] is True
        assert "rate" not in result
        assert "unit" not in result
        assert "source" not in result
        keys = {c["trade"] for c in result["candidates"]}
        assert keys == {"civil", "enm", "hort"}

    def test_named_trade_enm(self, has_db):
        result = tools.get_item("5.3", trade="enm")
        assert result["trade"] == "enm"
        assert result["trade_label"] == "Electrical and Mechanical"
        assert result["edition"] == "2025"
        assert result["rate"] == 7080.00
        assert result["unit"] == "Set"
        assert result["priced"] is True

    def test_named_trade_civil(self, has_db):
        result = tools.get_item("5.3", trade="civil")
        assert result["trade"] == "civil"
        assert result["trade_label"] == "Civil"
        assert result["edition"] == "2023"
        assert result["rate"] == 11505.50
        assert result["unit"] == "cum"
        assert result["source"]["trade"] == "civil"

    def test_bare_lookup_resolves_to_civil_when_unique(self, has_db):
        result = tools.get_item("6.4.1")
        assert result["trade"] == "civil"
        assert result["edition"] == "2023"
        assert result["rate"] == 9344.35

    def test_bare_lookup_resolves_to_enm_when_unique(self, has_db):
        result = tools.get_item("1.5")
        assert result["trade"] == "enm"
        assert result["edition"] == "2025"
        assert result["rate"] == 480.00
        assert result["unit"] == "Metre"

    def test_bare_lookup_resolves_to_hort_when_unique(self, has_db):
        result = tools.get_item("2.14.4")
        assert result["trade"] == "hort"
        assert result["edition"] == "2025"
        assert result["rate"] == 20.65
        assert result["unit"] == "Each"

    def test_ambiguous_heading_message_names_only_priced_trade(self, has_db):
        result = tools.get_item("2.1")
        assert result["ambiguous"] is True
        assert "priced in more than one" not in result["error"]
        priced = [c for c in result["candidates"] if c["priced"]]
        assert len(priced) == 1
        assert priced[0]["trade"] == "hort"
        assert priced[0]["rate"] == 119.00
        assert "Horticulture and Landscaping" in result["error"]
        assert "civil" in result["error"].lower()
        assert "Electrical and Mechanical" in result["error"]

    def test_all_heading_message_reports_headings_only(self, has_db):
        result = tools.get_item("10.6")
        assert result["ambiguous"] is True
        assert "is priced" not in result["error"]
        assert "unpriced heading" in result["error"]
        assert all(not c["priced"] for c in result["candidates"])

    def test_known_trade_with_missing_code_is_an_error(self, has_db):
        result = tools.get_item("6.4.1", trade="hort")
        assert "error" in result
        assert "No Horticulture and Landscaping item with code 6.4.1" in result["error"]

    def test_unknown_trade_is_an_error(self, has_db):
        result = tools.get_item("6.4.1", trade="nope")
        assert "error" in result
        assert "Unknown trade 'nope'" in result["error"]
        assert "civil, enm, hort" in result["error"]


class TestTradeAwareCheckRate:
    def test_ambiguous_code_returns_no_variance(self, has_db):
        result = tools.check_rate("5.3", 11505.50)
        assert result["ambiguous"] is True
        assert "percent_variance" not in result
        assert "candidates" in result
        assert "priced in more than one" in result["error"]
        assert all(c["priced"] for c in result["candidates"])

    def test_named_trade_matches(self, has_db):
        result = tools.check_rate("5.3", 11505.50, trade="civil")
        assert result["matches"] is True
        assert result["trade"] == "civil"
        assert result["edition"] == "2023"
        assert result["percent_variance"] == 0.0

    def test_named_enm_trade_matches(self, has_db):
        result = tools.check_rate("1.5", 480.00, trade="enm")
        assert result["matches"] is True
        assert result["trade"] == "enm"
        assert result["edition"] == "2025"


class TestBoqPathsStayCivil:
    def test_check_rows_treats_em_code_as_unknown(self, has_db):
        """Even though 1.5 is a valid E&M code, the BOQ path must stay civil."""
        rows = [_row("1.5", 480.00, unit="Metre", description="Wiring for light/power plug")]
        edition = Edition(year=2023, index_pct=None, rebate_pct=None)
        findings = boq_checks.check_rows(rows, edition, looks_like_dsr=True)
        assert any(f.check == "unknown-code" for f in findings)

