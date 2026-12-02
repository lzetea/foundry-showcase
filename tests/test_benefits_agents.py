from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agents.benefits.common import (
    REVIEW,
    SUPPORT,
    WORK_IQ_REQUEST,
    ApprovalRequiredError,
    ConsentRequiredError,
    build_handle,
    configured_definition,
    definition,
    demo_accounts,
    remote_base_url,
    run_turn,
)

ACCOUNTS = {"lucia.ejemplo@demo.onmicrosoft.com": "es-employee", "joao.exemplo@demo.onmicrosoft.com": "br-employee"}
WORK_IQ_CONNECTION = "/subscriptions/demo/resourceGroups/demo/providers/Microsoft.CognitiveServices/accounts/demo/projects/demo/connections/contoso-workiq"


@pytest.mark.parametrize("spec", [SUPPORT, REVIEW])
def test_native_agent_uses_only_server_side_tools_and_approval_gates(spec):
    result = definition(spec, "demo-model", "https://demo.example", "demo-connection").as_dict()
    assert result["kind"] == "prompt"
    assert result["model"] == "demo-model"
    assert result["reasoning"]["effort"] == "low"
    tools = result["tools"]
    assert all(tool["type"] == "mcp" for tool in tools)
    assert tools[0]["project_connection_id"] == "demo-connection"
    assert "headers" not in tools[0]
    assert "authorization" not in tools[0]
    assert set(tools[0]["allowed_tools"]) == set(spec.tools)
    approvals = tools[0]["require_approval"]
    assert set(approvals["always"]["tool_names"]) == set(spec.approval_tools)
    assert not set(approvals["never"]["tool_names"]) & set(spec.approval_tools)
    assert "MOCK" in result["instructions"]


def test_real_knowledge_mode_does_not_silently_use_mock_retrieval():
    from azure.ai.projects.models import MCPTool

    knowledge = MCPTool(server_label="knowledge", server_url="https://search.example/mcp")
    result = definition(SUPPORT, "demo-model", "https://demo.example", "demo-connection", knowledge).as_dict()
    assert "search_support_runbooks" not in result["tools"][0]["allowed_tools"]
    assert len(result["tools"]) == 2
    assert "Knowledge mode: FOUNDRY IQ" in result["instructions"]


def test_default_support_identity_is_presenter_selected_and_never_claims_work_iq():
    instructions = definition(SUPPORT, "demo-model", "https://demo.example", "demo-connection").as_dict()["instructions"]
    assert "## Identity: presenter-selected persona" in instructions
    assert "Do not claim Work IQ" in instructions
    assert "## Identity: Work IQ" not in instructions


def test_work_iq_mode_adds_delegated_tool_and_account_mapping():
    result = definition(
        SUPPORT, "demo-model", "https://demo.example", "demo-connection", work_iq=(WORK_IQ_CONNECTION, ACCOUNTS)
    ).as_dict()
    work_iq = [tool for tool in result["tools"] if tool["type"] == "work_iq_preview"]
    assert len(work_iq) == 1
    assert work_iq[0]["project_connection_id"] == WORK_IQ_CONNECTION
    instructions = result["instructions"]
    assert "## Identity: Work IQ" in instructions
    assert WORK_IQ_REQUEST in instructions
    assert "lucia.ejemplo@demo.onmicrosoft.com: es-employee" in instructions
    assert "joao.exemplo@demo.onmicrosoft.com: br-employee" in instructions
    assert "presenter-selected persona" not in instructions
    assert "Never reveal the account list" in instructions
    mcp = result["tools"][0]
    assert set(mcp["require_approval"]["always"]["tool_names"]) == {"create_support_ticket"}


def test_work_iq_is_rejected_for_the_review_demo_and_needs_a_connection():
    with pytest.raises(ValueError, match="only defined for the L1"):
        definition(REVIEW, "demo-model", "https://demo.example", "demo-connection", work_iq=(WORK_IQ_CONNECTION, ACCOUNTS))
    with pytest.raises(ValueError, match="connection ID"):
        definition(SUPPORT, "demo-model", "https://demo.example", "demo-connection", work_iq=(" ", ACCOUNTS))


def test_demo_accounts_parsing_normalises_and_validates():
    parsed = demo_accounts(" Lucia.Ejemplo@Demo.onmicrosoft.com=es-employee , joao.exemplo@demo.onmicrosoft.com=br-employee ")
    assert parsed == ACCOUNTS


@pytest.mark.parametrize(
    "value, message",
    [
        ("", "at least one"),
        ("lucia.ejemplo@demo.onmicrosoft.com", "must look like"),
        ("not-an-email=es-employee", "must look like"),
        ("lucia.ejemplo@demo.onmicrosoft.com=ceo", "Unknown demo persona"),
        ("a@demo.com=es-employee,A@demo.com=br-employee", "Duplicate"),
    ],
)
def test_demo_accounts_rejects_bad_mappings(value, message):
    with pytest.raises(ValueError, match=message):
        demo_accounts(value)


def test_configured_definition_builds_full_work_iq_connection_id(monkeypatch):
    monkeypatch.setenv("CONTOSO_KNOWLEDGE_MODE", "mock")
    monkeypatch.setenv("CONTOSO_MOCK_BASE_URL", "https://demo.example")
    monkeypatch.setenv("CONTOSO_WORKIQ_CONNECTION", "contoso-workiq")
    monkeypatch.setenv("CONTOSO_DEMO_ACCOUNTS", "lucia.ejemplo@demo.onmicrosoft.com=es-employee")
    monkeypatch.setattr("agents.shared.config.ENDPOINT", "https://acct.services.ai.azure.com/api/projects/proj")
    monkeypatch.setattr("agents.shared.config.SUBSCRIPTION_ID", "sub")
    monkeypatch.setattr("agents.shared.config.RESOURCE_GROUP", "rg")
    tools = configured_definition(SUPPORT, "demo-model").as_dict()["tools"]
    work_iq = next(tool for tool in tools if tool["type"] == "work_iq_preview")
    assert work_iq["project_connection_id"] == (
        "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.CognitiveServices"
        "/accounts/acct/projects/proj/connections/contoso-workiq"
    )
    review_tools = configured_definition(REVIEW, "demo-model").as_dict()["tools"]
    assert all(tool["type"] != "work_iq_preview" for tool in review_tools)


@pytest.mark.parametrize(
    "url",
    ["", "http://demo.example", "https://localhost", "https://user:password@example.com",
     "https://demo.example?token=secret", "https://demo.example/#fragment", "https://demo.example/mcp"],
)
def test_agent_rejects_invalid_remote_endpoint(url):
    with pytest.raises(ValueError):
        remote_base_url(url)


def _response(output=(), text="", response_id="response-1", status="completed"):
    return SimpleNamespace(
        output=list(output), output_text=text, id=response_id, status=status, error=None, incomplete_details=None
    )


def _client(*responses):
    client = MagicMock()
    client.with_options.return_value = client
    client.responses.create.side_effect = responses
    return client


def _approval():
    return SimpleNamespace(
        type="mcp_approval_request", name="create_support_ticket", id="approval-1", arguments='{"draft_id":"demo"}'
    )


def test_noninteractive_invocation_never_approves_a_write():
    client = _client(_response([_approval()]))
    with pytest.raises(ApprovalRequiredError, match="no write was auto-approved"):
        run_turn(client, SUPPORT, "3", "Open the ticket")
    assert client.responses.create.call_count == 1


@pytest.mark.parametrize("decision", [True, False])
def test_interactive_approval_preserves_human_decision_and_response_chain(decision):
    client = _client(_response([_approval()]), _response(text="Mock result", response_id="response-2"))
    answer, response_id = run_turn(
        client, SUPPORT, "3", "Confirm", previous_response_id="previous-turn", approve=lambda *_: decision
    )
    assert (answer, response_id) == ("Mock result", "response-2")
    first, second = client.responses.create.call_args_list
    assert first.kwargs["previous_response_id"] == "previous-turn"
    assert second.kwargs["previous_response_id"] == "response-1"
    assert second.kwargs["input"][0]["approve"] is decision
    assert first.kwargs["extra_body"]["agent_reference"]["version"] == "3"


def test_tool_failure_or_empty_answer_is_not_success():
    failure = SimpleNamespace(type="mcp_call", name="get_service_status", error="Not authorized")
    with pytest.raises(RuntimeError, match="MCP tool failed"):
        run_turn(_client(_response([failure], text="Everything is fine")), SUPPORT, "3", "Status")
    with pytest.raises(RuntimeError, match="no text"):
        run_turn(_client(_response()), SUPPORT, "3", "Status")


def test_empty_prompt_is_rejected_before_api_call():
    client = _client()
    with pytest.raises(ValueError, match="non-empty"):
        run_turn(client, SUPPORT, "3", " ")
    client.responses.create.assert_not_called()


def test_missing_search_configuration_never_silently_downgrades(monkeypatch):
    monkeypatch.setenv("CONTOSO_KNOWLEDGE_MODE", "foundry-iq")
    monkeypatch.setenv("CONTOSO_MOCK_BASE_URL", "https://demo.example")
    monkeypatch.setattr("agents.shared.config.SEARCH_ENDPOINT", "")
    with pytest.raises(ValueError, match="requires AZURE_AI_SEARCH_ENDPOINT"):
        configured_definition(SUPPORT, "demo-model")


def test_adapter_selects_latest_numeric_version_without_creating_one(monkeypatch):
    project = MagicMock()
    project.agents.list_versions.return_value = [
        SimpleNamespace(version="2"), SimpleNamespace(version="11"), SimpleNamespace(version="9")
    ]
    client = _client(_response(text="Synthetic answer"))
    monkeypatch.setattr("agents.shared.config.get_clients", lambda: (project, client))
    handle = build_handle(SUPPORT)
    assert handle.version == "11"
    assert handle.invoke("Status") == "Synthetic answer"
    project.agents.create_version.assert_not_called()


def test_missing_agent_is_an_explicit_setup_error(monkeypatch):
    project = MagicMock()
    project.agents.list_versions.return_value = []
    monkeypatch.setattr("agents.shared.config.get_clients", lambda: (project, _client()))
    with pytest.raises(RuntimeError, match="No versions"):
        build_handle(SUPPORT)
    project.agents.create_version.assert_not_called()


def _consent_request(link="https://consent.example/sign-in"):
    return SimpleNamespace(type="oauth_consent_request", consent_link=link, id="consent-1")


def test_noninteractive_invocation_surfaces_the_sign_in_link():
    client = _client(_response([_consent_request()]))
    with pytest.raises(ConsentRequiredError) as error:
        run_turn(client, SUPPORT, "2", "Hola")
    assert error.value.link == "https://consent.example/sign-in"
    assert client.responses.create.call_count == 1


def test_interactive_sign_in_resubmits_the_same_prompt_on_the_same_chain():
    seen = []
    client = _client(_response([_consent_request()]), _response(text="Hola Lucía", response_id="response-2"))
    answer, response_id = run_turn(client, SUPPORT, "2", "Hola", consent=seen.append)
    assert (answer, response_id) == ("Hola Lucía", "response-2")
    assert seen == ["https://consent.example/sign-in"]
    retry = client.responses.create.call_args_list[1].kwargs
    assert retry["input"] == "Hola"
    assert retry["previous_response_id"] == "response-1"
    assert retry["extra_body"]["agent_reference"]["version"] == "2"


def test_support_links_are_plain_addresses_from_the_real_document_list():
    import importlib

    instructions = definition(SUPPORT, "demo-model", "https://demo.example", "demo-connection").as_dict()["instructions"]
    documents = importlib.import_module("agents.benefits.06_l1_support.domain").knowledge_documents()
    assert "## Source links" in instructions
    for document in documents:
        assert f"https://demo.example{document['source_path']}" in instructions
    assert "Never write citation markers" in instructions
    assert "placeholder status-page addresses" in instructions


def test_support_agent_does_not_announce_demo_data():
    instructions = definition(
        SUPPORT, "demo-model", "https://demo.example", "demo-connection", work_iq=(WORK_IQ_CONNECTION, ACCOUNTS)
    ).as_dict()["instructions"].lower()
    assert "synthetic demo data" not in instructions
    assert "synthetic demo inventory" not in instructions
    assert "simulated servicenow" not in instructions
    assert "never describe the data" in instructions


def test_review_agent_gets_no_support_links():
    instructions = definition(REVIEW, "demo-model", "https://demo.example", "demo-connection").as_dict()["instructions"]
    assert "## Source links" not in instructions
