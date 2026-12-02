"""Tests for the synthetic Woodgrove fund data & RFP workspace API (scenario 08)."""

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agents" / "asset_management" / "08_rfp_copilot"))

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

KEY = "k" * 40
HEADERS = {"x-woodgrove-backend-key": KEY}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WOODGROVE_BACKEND_KEY", KEY)
    monkeypatch.setenv("WOODGROVE_DRAFTS_DB", str(tmp_path / "drafts.sqlite3"))
    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    app_module = importlib.import_module("fund_api.app")
    with TestClient(app_module.app) as test_client:
        yield test_client


def _draft(**overrides):
    body = {
        "consultant": "Meridian Consulting Group (fictional)",
        "fund_id": "HGE",
        "title": "Meridian DDQ - performance section",
        "sections": [{"question": "Provide 1/3/5/10-year returns.", "answer": "Net 9.67% (1Y)...", "sources": ["get_fund_performance"]}],
        "compliance_review": {"status": "approved_with_edits", "notes": "Added standard performance disclosure."},
    }
    body.update(overrides)
    return body


def test_health_is_open_but_business_routes_require_the_gateway_key(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/funds").status_code == 401
    assert client.get("/funds", headers={"x-woodgrove-backend-key": "wrong"}).status_code == 401
    assert client.get("/funds", headers=HEADERS).status_code == 200


def test_missing_backend_key_configuration_fails_closed(client, monkeypatch):
    monkeypatch.delenv("WOODGROVE_BACKEND_KEY")
    assert client.get("/funds", headers=HEADERS).status_code == 503


def test_reference_routes(client):
    funds = client.get("/funds", headers=HEADERS).json()["funds"]
    assert {f["fund_id"] for f in funds} == {"HGE", "LCP", "SLG"}
    profile = client.get("/funds/hge", headers=HEADERS).json()
    assert profile["fund_id"] == "HGE" and "team" not in profile
    team = client.get("/funds/HGE/team", headers=HEADERS).json()
    assert team["portfolio_managers"][0]["name"] == "Elena Marsh, CFA"
    holdings = client.get("/funds/HGE/holdings", headers=HEADERS).json()
    assert len(holdings["top_holdings"]) == 10
    assert client.get("/funds/NOPE", headers=HEADERS).status_code == 404
    assert client.get("/firm", headers=HEADERS).json()["short_name"] == "Woodgrove"


def test_performance_reports_gross_and_net(client):
    result = client.get("/funds/HGE/performance", headers=HEADERS).json()
    first = result["periods"][0]
    assert {"gross_pct", "net_pct", "benchmark_pct"} <= set(first)
    assert "Net returns are net" in result["net_of_fee_basis"]
    calendar = client.get("/funds/HGE/calendar-returns", headers=HEADERS).json()
    assert calendar["years"][0]["partial"] is True


def test_fee_schedule_blends_tiers_for_a_mandate(client):
    result = client.get("/funds/HGE/fees", params={"mandate_usd_mm": 150}, headers=HEADERS).json()
    fee = result["mandate_fee"]
    assert fee["annual_fee_usd"] == 825000
    assert fee["effective_fee_pct"] == pytest.approx(0.55)
    assert fee["meets_minimum"] is True
    small = client.get("/funds/LCP/fees", params={"mandate_usd_mm": 40}, headers=HEADERS).json()
    assert small["mandate_fee"]["meets_minimum"] is False
    assert client.get("/funds/HGE/fees", params={"mandate_usd_mm": 0}, headers=HEADERS).status_code == 422


def test_draft_writes_are_idempotent(client):
    first = client.post("/rfp-drafts", json=_draft(), headers=HEADERS)
    assert first.status_code == 201
    body = first.json()
    assert body["draft_id"] == "DDQ-DRAFT-0001" and body["created"] is True
    retry = client.post("/rfp-drafts", json=_draft(), headers=HEADERS).json()
    assert retry["draft_id"] == "DDQ-DRAFT-0001" and retry["created"] is False
    keyed = client.post("/rfp-drafts", json=_draft(title="v2", idempotency_key="abc"), headers=HEADERS).json()
    keyed_retry = client.post("/rfp-drafts", json=_draft(title="changed", idempotency_key="abc"), headers=HEADERS).json()
    assert keyed["draft_id"] == keyed_retry["draft_id"] == "DDQ-DRAFT-0002"
    fetched = client.get("/rfp-drafts/ddq-draft-0001", headers=HEADERS).json()
    assert fetched["title"] == "Meridian DDQ - performance section"
    assert "synthetic" in fetched["system"]
    assert len(client.get("/rfp-drafts", headers=HEADERS).json()["drafts"]) == 2
    assert client.get("/rfp-drafts/DDQ-DRAFT-9999", headers=HEADERS).status_code == 404


def test_draft_validation(client):
    assert client.post("/rfp-drafts", json=_draft(fund_id="NOPE"), headers=HEADERS).status_code == 404
    assert client.post("/rfp-drafts", json=_draft(sections=[]), headers=HEADERS).status_code == 422


def test_openapi_operation_ids_are_stable_tool_names(client):
    spec = client.get("/openapi.json").json()
    operation_ids = {op["operationId"] for path in spec["paths"].values() for op in path.values()}
    assert operation_ids == {
        "get_firm_overview", "list_funds", "get_fund_profile", "get_fund_performance",
        "get_calendar_year_returns", "get_fund_fees", "get_holdings_summary",
        "get_investment_team", "save_rfp_draft", "get_rfp_draft", "list_rfp_drafts",
    }
    assert "/healthz" not in spec["paths"]


def test_committed_apim_openapi_contract_is_in_sync():
    exporter = importlib.import_module("fund_api.openapi_export")
    committed = (ROOT / "infra" / "scenarios" / "rfp-copilot" / "fund-api.openapi.json").read_text(encoding="utf-8")
    assert committed == exporter.render(), "Run: python -m fund_api.openapi_export (from agents/asset_management/08_rfp_copilot)"
    spec = exporter.build_spec()
    assert spec["openapi"] == "3.0.3"
    rendered = exporter.render()
    assert '"type": "null"' not in rendered and "backend-key" not in rendered
