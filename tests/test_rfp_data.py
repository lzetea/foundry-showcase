"""Tests for the synthetic Woodgrove data and analytics layer (scenario 08)."""

import csv
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agents" / "asset_management" / "08_rfp_copilot"))

store = importlib.import_module("funddata.store")
perf = importlib.import_module("funddata.perf")
risk = importlib.import_module("funddata.risk")
generate = importlib.import_module("funddata.generate")


def test_reference_data_is_consistent():
    funds = store.funds()
    assert [f["fund_id"] for f in funds] == ["HGE", "LCP", "SLG"]
    assert store.as_of() == "2026-06-30"
    for fund in funds:
        assert fund["separate_account_fee_schedule"]["tiers"][-1]["to_usd_mm"] is None
        classes = {c["class"]: c for c in fund["share_classes"]}
        assert classes["Y"]["net_expense_ratio_pct"] == fund["net_expense_ratio_for_net_returns_pct"]
        assert abs(sum(fund["sector_weights_pct"].values()) - 100) < 0.2
        assert abs(sum(fund["region_weights_pct"].values()) - 100) < 0.2


def test_fund_lookup_accepts_ids_and_names_and_rejects_unknown():
    assert store.normalize_fund_id(" hge ") == "HGE"
    assert store.normalize_fund_id("Lakeshore Core Plus Bond Fund") == "LCP"
    with pytest.raises(store.UnknownFundError):
        store.fund("NOPE")


def test_monthly_series_cover_inception_to_as_of():
    for fund in store.funds():
        series = store.monthly_returns(fund["fund_id"])
        assert len(series) == 144
        assert series[0].month == "2014-07" and series[-1].month == "2026-06"
        assert all(r.net < r.gross for r in series)


def test_generator_is_deterministic_and_matches_committed_csv():
    rows = generate.generate()
    assert rows == generate.generate()
    with (ROOT / "data" / "woodgrove-am" / "returns_monthly.csv").open(encoding="utf-8", newline="") as handle:
        assert list(csv.DictReader(handle)) == rows


def test_trailing_returns_periods_and_fee_drag():
    result = perf.trailing_returns("HGE")
    periods = {p["period"]: p for p in result["periods"]}
    assert list(periods) == ["1Y", "3Y", "5Y", "10Y", "Since inception"]
    assert periods["1Y"]["annualized"] is False and periods["3Y"]["annualized"] is True
    for row in periods.values():
        assert row["net_pct"] < row["gross_pct"]
        assert row["excess_net_pct"] == pytest.approx(row["net_pct"] - row["benchmark_pct"], abs=0.02)
    assert periods["10Y"]["start_month"] == "2016-07"


def test_calendar_years_flag_partial_years():
    years = {y["year"]: y for y in perf.calendar_year_returns("LCP")["years"]}
    assert years["2014"]["partial"] and years["2014"]["months"] == 6
    assert years["2026"]["partial"] and years["2026"]["months"] == 6
    assert not years["2020"]["partial"]


def test_risk_metrics_are_internally_consistent():
    result = risk.risk_metrics("HGE", years=3)
    assert result["window"] == {"years": 3, "start_month": "2023-07", "end_month": "2026-06"}
    assert result["tracking_error_pct"] > 0
    implied_ir = (result["annualized_return_pct"] - result["benchmark_annualized_return_pct"]) / result["tracking_error_pct"]
    assert result["information_ratio"] == pytest.approx(implied_ir, abs=0.02)
    assert result["max_drawdown_pct"] <= 0
    assert "sqrt(12)" in result["methodology"]


def test_risk_metrics_validate_inputs():
    with pytest.raises(ValueError):
        risk.risk_metrics("HGE", years=3, basis="after-tax")
    with pytest.raises(ValueError):
        risk.risk_metrics("HGE", years=20)
    gross = risk.risk_metrics("HGE", years=5, basis="gross")
    net = risk.risk_metrics("HGE", years=5, basis="net")
    assert gross["annualized_return_pct"] > net["annualized_return_pct"]
