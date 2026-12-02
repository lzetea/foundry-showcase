import importlib
import runpy
from pathlib import Path
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from agents.benefits.tools.deploy import stage_context
from agents.benefits.tools.knowledge import index_documents
from agents.benefits.tools.server import Settings, create_app
from agents.benefits.common import REVIEW, SUPPORT

KEY = "synthetic-test-token-not-a-secret-000000000000"
BASE_URL = "http://127.0.0.1:8091"


@pytest.fixture
def client(tmp_path: Path):
    settings = Settings(api_key=KEY, base_url=BASE_URL, database=tmp_path / "demo.sqlite3")
    with TestClient(create_app(settings), base_url=BASE_URL) as session:
        yield session


def _rpc(client, method: str, params: dict | None = None, token: str = KEY):
    response = client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": str(uuid4()), "method": method, "params": params or {}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "error" not in body, body
    return body["result"]


def _call(client, name: str, arguments: dict | None = None):
    result = _rpc(client, "tools/call", {"name": name, "arguments": arguments or {}})
    assert not result.get("isError"), result
    structured = result["structuredContent"]
    return structured["result"] if set(structured) == {"result"} else structured


def test_health_and_authentication(client):
    assert client.get("/healthz").json()["synthetic"] is True
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401
    assert KEY not in response.text
    response = client.post("/mcp/", headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401


def test_mcp_initialize_and_exact_agent_tool_catalog(client):
    initialized = _rpc(client, "initialize", {
        "protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "contoso-tests", "version": "1"},
    })
    assert initialized["serverInfo"]["name"] == "Contoso Benefits synthetic demo systems"
    tools = {tool["name"]: tool for tool in _rpc(client, "tools/list")["tools"]}
    assert set(tools) == set(SUPPORT.tools) | set(REVIEW.tools)
    assert all(tool["outputSchema"]["type"] == "object" for tool in tools.values())
    assert tools["create_support_ticket"]["annotations"]["readOnlyHint"] is False
    assert tools["get_support_ticket"]["annotations"]["readOnlyHint"] is True
    assert tools["distribute_service_review"]["annotations"]["idempotentHint"] is True


def test_support_journey_uses_real_resolvable_mock_citations_and_saved_ticket(client):
    persona = _call(client, "get_employee_context", {"persona_id": "es-employee"})
    assert persona["synthetic"] is True
    answer = _call(client, "search_support_runbooks", {
        "query": "Mi VPN se corta cada ma\u00f1ana, \u00bfqu\u00e9 hago?", "language": "es",
    })
    assert answer["matches"]
    for match in answer["matches"]:
        assert match["source_url"].startswith(BASE_URL)
        document = client.get(match["source_url"])
        assert document.status_code == 200
        assert "SYNTHETIC DEMO DOCUMENT" in document.text
    status = _call(client, "get_service_status", {"service_id": "vpn", "country": "ES"})
    assert status["synthetic"] is True
    draft = _call(client, "draft_support_ticket", {
        "persona_id": "es-employee", "service_id": "vpn", "summary": "Synthetic morning VPN disconnects",
    })
    assert draft["status"] == "draft"
    assert "ticket_number" not in draft
    ticket = _call(client, "create_support_ticket", {"draft_id": draft["draft_id"]})
    assert ticket["status"] == "mock_created"
    replay = _call(client, "create_support_ticket", {"draft_id": draft["draft_id"]})
    assert replay == ticket
    assert _call(client, "get_support_ticket", {"ticket_number": ticket["ticket_number"]}) == ticket


@pytest.mark.parametrize("country", ["ES", "BR", "FR"])
def test_review_journey_downloads_exact_pack_and_never_sends_messages(client, country):
    kpis = _call(client, "get_service_kpis", {"country": country, "month": "2026-09"})
    assert kpis["synthetic"] is True
    pack = _call(client, "build_service_review", {"country": country, "month": "2026-09"})
    assert pack["status"] == "ready"
    download = client.get(pack["download_url"])
    assert download.status_code == 200
    assert download.text == pack["markdown"]
    assert "attachment" in download.headers["content-disposition"]
    assert _call(client, "get_service_review", {"report_id": pack["report_id"]}) == pack
    targets = _call(client, "get_delivery_targets", {"country": country})
    assert targets
    receipt = _call(client, "distribute_service_review", {"report_id": pack["report_id"], "channel": "teams"})
    assert receipt["status"] == "simulated"
    assert receipt["delivered"] is False
    assert receipt["recipients"] == targets
    assert _call(client, "distribute_service_review", {"report_id": pack["report_id"], "channel": "teams"}) == receipt


def test_mcp_domain_errors_are_reported_not_disguised_as_success(client):
    result = _rpc(client, "tools/call", {
        "name": "get_service_kpis", "arguments": {"country": "Atlantis", "month": "2026-09"},
    })
    assert result["isError"] is True
    result = _rpc(client, "tools/call", {
        "name": "create_support_ticket", "arguments": {"draft_id": str(uuid4())},
    })
    assert result["isError"] is True
    assert client.get(f"/reports/{uuid4()}").status_code == 404


def test_knowledge_documents_and_index_source_urls_match(client):
    for scenario in (SUPPORT.scenario, REVIEW.scenario):
        documents = index_documents(scenario, "https://demo.example/contoso-demo")
        assert documents
        assert len({document["id"] for document in documents}) == len(documents)
        for document in documents:
            path = document["url"].removeprefix("https://demo.example/contoso-demo")
            page = client.get(path)
            assert page.status_code == 200
            assert document["title"] in page.text


def test_build_context_contains_only_allowlisted_runtime_and_synthetic_data(tmp_path):
    destination = tmp_path / "staged"
    stage_context(destination)
    paths = {path.relative_to(destination).as_posix() for path in destination.rglob("*") if path.is_file()}
    assert paths == {
        "Dockerfile", "requirements.txt", "agents/__init__.py", "agents/benefits/__init__.py",
        "agents/benefits/tools/__init__.py", "agents/benefits/tools/server.py", "agents/benefits/tools/store.py",
        "agents/benefits/06_l1_support/__init__.py", "agents/benefits/06_l1_support/domain.py",
        "agents/benefits/07_service_review/__init__.py", "agents/benefits/07_service_review/domain.py",
        "data/contoso-benefits/support.json", "data/contoso-benefits/service_review.json",
    }


def test_registry_and_eval_queries_are_contoso_specific():
    from agents.benefits.tools.evaluation import evaluation_rows
    from agents.shared.registry import SCENARIOS

    for spec in (SUPPORT, REVIEW):
        assert spec.scenario in SCENARIOS
        adapter = importlib.import_module(f"agents.benefits.{spec.scenario}.scenario")
        assert callable(adapter.build_handle)
        rows = evaluation_rows(spec.scenario)
        assert [row["query"] for row in rows] == list(spec.queries)
        assert all(row["context"] and row["ground_truth"] for row in rows)
        assert all("synthetic" in row["context"].lower() for row in rows)


@pytest.mark.parametrize("key", ["", "short", "unsafe whitespace token that is long enough", "\u00e9" * 32])
def test_bad_secret_is_rejected(key):
    with pytest.raises(ValueError, match="token"):
        Settings(api_key=key)


def test_non_local_http_endpoint_is_rejected():
    with pytest.raises(ValueError, match="HTTPS"):
        Settings(api_key=KEY, base_url="http://demo.example")


def test_load_generator_selects_demo_prompts_and_preserves_custom_and_travel_sources(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "load-test.py"
    module = runpy.run_path(str(script))
    select = module["_select_prompts"]
    for spec in (SUPPORT, REVIEW):
        prompts, source = select(spec.scenario)
        assert prompts == list(spec.queries)
        assert spec.scenario in source
    custom = tmp_path / "custom.jsonl"
    custom.write_text('{"query": "Explicit presenter prompt"}\n', encoding="utf-8")
    assert select(SUPPORT.scenario, custom) == (["Explicit presenter prompt"], str(custom))
    travel, _ = select("01_prompt_agent")
    travel_path = module["DEFAULT_PROMPTS"] if module["DEFAULT_PROMPTS"].exists() else module["EVAL_PROMPTS"]
    assert travel == module["_load_prompts"](travel_path)


def test_telemetry_failure_does_not_stop_the_tool_service(monkeypatch):
    import sys
    import types

    from agents.benefits.tools import server

    broken = types.ModuleType("azure.monitor.opentelemetry")

    def fail(**_):
        raise ImportError("cannot import name 'LogData'")

    broken.configure_azure_monitor = fail
    monkeypatch.setitem(sys.modules, "azure.monitor.opentelemetry", broken)
    assert server.configure_telemetry("InstrumentationKey=00000000-0000-0000-0000-000000000000") is False
    assert server.configure_telemetry(None) is False
