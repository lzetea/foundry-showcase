"""Tests for the LangChain portfolio-analytics A2A server (scenario 08).

The LLM is replaced with a fake runner, so these tests exercise the A2A
contract (agent card, auth, JSON-RPC 1.0 and 0.3 compatibility) and the
deterministic tools without any cloud calls.
"""

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agents" / "asset_management" / "08_rfp_copilot"))

pytest.importorskip("a2a")
pytest.importorskip("langchain_core")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

KEY = "a" * 40


async def fake_runner(question: str) -> str:
    return f"analytics for: {question}"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("WOODGROVE_ANALYTICS_API_KEY", KEY)
    monkeypatch.setenv("WOODGROVE_ANALYTICS_PUBLIC_URL", "https://analytics.example.test/")
    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    server = importlib.import_module("portfolio_analytics.server")
    with TestClient(server.create_app(runner=fake_runner)) as test_client:
        yield test_client


def test_agent_card_is_public_and_serves_v1_and_v03_fields(client):
    card = client.get("/.well-known/agent-card.json").json()
    assert card["name"] == "woodgrove-analytics"
    assert card["skills"][0]["id"] == "fund-risk-analytics"
    assert card["supportedInterfaces"][0]["protocolVersion"] == "1.0"
    assert card["supportedInterfaces"][0]["url"] == "https://analytics.example.test/"
    assert card["url"] == "https://analytics.example.test/"
    assert "apiKey" in card["securitySchemes"]


def test_rpc_requires_the_api_key(client):
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {}}
    assert client.post("/", json=body).status_code == 401
    assert client.post("/", json=body, headers={"x-api-key": "wrong"}).status_code == 401


def test_send_message_v1(client):
    body = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "SendMessage",
        "params": {"message": {"messageId": "m-1", "role": "ROLE_USER", "parts": [{"text": "3y TE for HGE"}]}},
    }
    response = client.post("/", json=body, headers={"x-api-key": KEY, "A2A-Version": "1.0"})
    assert response.status_code == 200, response.text
    payload = json.dumps(response.json())
    assert "analytics for: 3y TE for HGE" in payload


def test_send_message_v03_compat(client):
    body = {
        "jsonrpc": "2.0",
        "id": "2",
        "method": "message/send",
        "params": {"message": {"messageId": "m-2", "role": "user", "kind": "message", "parts": [{"kind": "text", "text": "max drawdown LCP"}]}},
    }
    response = client.post("/", json=body, headers={"x-api-key": KEY})
    assert response.status_code == 200, response.text
    assert "analytics for: max drawdown LCP" in json.dumps(response.json())


def test_tools_are_deterministic_and_explicit_on_errors():
    agent = importlib.import_module("portfolio_analytics.agent")
    metrics = json.loads(agent.compute_risk_metrics.invoke({"fund_id": "HGE", "years": 3}))
    assert metrics["fund_id"] == "HGE" and metrics["basis"] == "net"
    unknown = json.loads(agent.compute_risk_metrics.invoke({"fund_id": "XYZ"}))
    assert "Unknown fund" in unknown["error"]
    too_long = json.loads(agent.compute_risk_metrics.invoke({"fund_id": "HGE", "years": 20}))
    assert "error" in too_long
    funds = json.loads(agent.list_funds.invoke({}))
    assert len(funds["funds"]) == 3
