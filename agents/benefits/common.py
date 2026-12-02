"""Native Foundry prompt-agent lifecycle for the two synthetic Contoso Benefits demos."""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from agents.shared.registry import AgentHandle

ROOT = Path(__file__).resolve().parents[2]
MCP_CONNECTION_NAME = "contoso-demo-tools"
MAX_APPROVAL_ROUNDS = 5
# Low effort keeps Teams turns responsive; deterministic tools do the calculations.
REASONING_EFFORT = "low"
WORK_IQ_REQUEST = (
    "Return my display name, email address (user principal name), job title, "
    "department and country from my Microsoft 365 profile. Reply with only these fields."
)


@dataclass(frozen=True)
class DemoSpec:
    scenario: str
    name: str
    title: str
    tools: tuple[str, ...]
    approval_tools: tuple[str, ...]
    queries: tuple[str, ...]


SUPPORT = DemoSpec(
    scenario="06_l1_support",
    name="contoso-demo-l1-support",
    title="Contoso Benefits demo - L1 Support",
    tools=(
        "list_demo_personas",
        "get_employee_context",
        "search_support_runbooks",
        "get_service_status",
        "draft_support_ticket",
        "create_support_ticket",
        "get_support_ticket",
    ),
    approval_tools=("create_support_ticket",),
    queries=(
        "Usa la persona ficticia es-employee. Mi VPN se corta cada ma\u00f1ana, \u00bfqu\u00e9 hago?",
        "Use the demo persona br-employee. My VPN drops every morning, what should I do?",
        "Show the synthetic VPN service status and known incidents for ES.",
    ),
)
REVIEW = DemoSpec(
    scenario="07_service_review",
    name="contoso-demo-service-review",
    title="Contoso Benefits demo - The time-stealer",
    tools=(
        "get_service_kpis",
        "build_service_review",
        "get_service_review",
        "get_delivery_targets",
        "distribute_service_review",
    ),
    approval_tools=("distribute_service_review",),
    queries=(
        "Give me September 2026 service KPIs for Spain using the synthetic dataset.",
        "Build the monthly service review pack for ES, 2026-09, with the demo template. Do not distribute it.",
        "Who are the fictional service delivery managers for Brazil?",
    ),
)
SPECS = {spec.scenario: spec for spec in (SUPPORT, REVIEW)}


def remote_base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Set CONTOSO_MOCK_BASE_URL to the deployed HTTPS tool-service base URL. "
            "Foundry/Teams cannot call localhost; do not include /mcp or a token."
        )
    if parsed.path.rstrip("/").endswith("/mcp"):
        raise ValueError("CONTOSO_MOCK_BASE_URL is the service base URL, without /mcp.")
    return value


def knowledge_mode() -> str:
    mode = os.environ.get("CONTOSO_KNOWLEDGE_MODE", "foundry-iq")
    if mode not in {"foundry-iq", "mock"}:
        raise ValueError("CONTOSO_KNOWLEDGE_MODE must be 'foundry-iq' or 'mock'.")
    return mode


def project_resource_id(endpoint: str, subscription: str, resource_group: str) -> str:
    parsed = urlsplit(endpoint)
    segments = parsed.path.strip("/").split("/")
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or len(segments) != 3
        or segments[:2] != ["api", "projects"]
        or not subscription
        or not resource_group
    ):
        raise ValueError("Set the repository's Foundry project endpoint, subscription ID and resource group.")
    account = parsed.hostname.split(".")[0]
    return (
        f"/subscriptions/{subscription}/resourceGroups/{resource_group}"
        f"/providers/Microsoft.CognitiveServices/accounts/{account}/projects/{segments[2]}"
    )


def demo_accounts(value: str) -> dict[str, str]:
    """Parse ``upn=persona,upn=persona`` and check each persona exists in the fixtures."""
    import importlib

    personas = {p["id"] for p in importlib.import_module("agents.benefits.06_l1_support.domain").list_personas()}
    accounts: dict[str, str] = {}
    for entry in filter(None, (part.strip() for part in value.split(","))):
        email, separator, persona = entry.partition("=")
        email, persona = email.strip().lower(), persona.strip()
        if not separator or "@" not in email or not persona:
            raise ValueError("CONTOSO_DEMO_ACCOUNTS entries must look like user@tenant.onmicrosoft.com=es-employee.")
        if persona not in personas:
            raise ValueError(f"Unknown demo persona {persona!r}; expected one of {sorted(personas)}.")
        if email in accounts:
            raise ValueError(f"Duplicate demo account {email}.")
        accounts[email] = persona
    if not accounts:
        raise ValueError("Work IQ identity mode needs at least one CONTOSO_DEMO_ACCOUNTS mapping.")
    return accounts


def identity_instructions(accounts: dict[str, str] | None) -> str:
    if accounts is None:
        return (
            "\n## Identity: presenter-selected persona\n\n"
            "- You are not told who is signed in to Teams, and no identity tool is attached. "
            "Do not claim Work IQ or any other system identified the user; the employee context "
            "tool is a mock. Never infer a real identity or device from a display name or the prompt.\n"
            "- Use a persona selected by the presenter. If none is selected, list the demo personas "
            "by display name only and ask which one to use. Remember the selection in this "
            "conversation only. Do not silently default to a persona.\n"
        )
    mapping = "\n".join(f"  - {email}: {persona}" for email, persona in sorted(accounts.items()))
    return (
        "\n## Identity: Work IQ (real Microsoft 365 profile)\n\n"
        "- Your first action in every new conversation is to call the Work IQ tool, before any "
        "other tool and before writing any text, even for a greeting or an urgent problem. Call it "
        f'once, with exactly this request: "{WORK_IQ_REQUEST}" Send nothing else to Work IQ: never '
        "the user's question, runbook content or ticket data.\n"
        "- Only after Work IQ has returned, match the returned email address, ignoring case, "
        "against these demo accounts:\n"
        f"{mapping}\n"
        "- Call get_employee_context for the matched persona to add the device context.\n"
        "- Greet the user by first name and, in one short sentence in the user's language, say you "
        "recognised them from their Microsoft 365 profile through Work IQ.\n"
        "- If Work IQ requires sign-in, fails, or returns an email that is not listed, say so in one "
        "sentence without repeating the email address. Never say you could not match the user "
        "unless Work IQ actually returned. Then use the demo persona named in the prompt, "
        "or list the demo personas by display name only and ask which one to use. Never reveal the "
        "account list above. Never infer identity from a display name or the prompt alone.\n"
        "- Remember the identity for the rest of the conversation. Do not call Work IQ again unless "
        "the user asks who they are.\n"
    )


def source_links(base_url: str) -> str:
    """Runbook page addresses, because Teams drops citation annotations but renders links."""
    import importlib

    documents = importlib.import_module("agents.benefits.06_l1_support.domain").knowledge_documents()
    pages = "\n".join(f"  - {doc['title']}: {base_url}{doc['source_path']}" for doc in documents)
    return (
        "\n## Source links\n\n"
        "- Teams shows plain links but not citation markers. After the steps, add one line with "
        "the runbook you used as a markdown link: `Fuente: [title](address)` in Spanish, "
        "`Fonte: [title](address)` in Portuguese, `Source: [title](address)` in English.\n"
        "- Never write citation markers such as 【4:0†source】 or bare document ids.\n"
        "- Use only these addresses:\n"
        f"{pages}\n"
        "- Incident records carry placeholder status-page addresses: never show them.\n"
    )


def definition(
    spec: DemoSpec,
    model: str,
    base_url: str,
    connection_name: str,
    knowledge_tool=None,
    work_iq: tuple[str, dict[str, str]] | None = None,
):
    from azure.ai.projects.models import (
        MCPTool,
        MCPToolFilter,
        MCPToolRequireApproval,
        PromptAgentDefinition,
        Reasoning,
    )

    base_url = remote_base_url(base_url)
    if not model.strip() or not connection_name.strip():
        raise ValueError("A deployed model and an authenticated MCP project connection are required.")
    if work_iq is not None and spec.scenario != SUPPORT.scenario:
        raise ValueError("Work IQ identity mode is only defined for the L1 support demo.")
    tools = list(spec.tools)
    if knowledge_tool is not None and "search_support_runbooks" in tools:
        tools.remove("search_support_runbooks")
    instructions = (ROOT / "agents" / "benefits" / spec.scenario / "instructions.md").read_text(encoding="utf-8")
    if knowledge_tool is None:
        instructions += (
            "\nKnowledge mode: MOCK. Knowledge retrieval is a synthetic local repository, "
            "not live Foundry IQ. Say so when explaining the architecture.\n"
        )
    else:
        instructions += (
            "\nKnowledge mode: FOUNDRY IQ. Use knowledge_base_retrieve to retrieve the "
            "runbooks, templates and SLA rules, and cite their source URLs.\n"
        )
    extra_tools = [knowledge_tool] if knowledge_tool is not None else []
    if spec.scenario == SUPPORT.scenario:
        instructions += source_links(base_url)
        instructions += identity_instructions(work_iq[1] if work_iq else None)
    if work_iq is not None:
        connection_id, _ = work_iq
        if not connection_id.strip():
            raise ValueError("Work IQ identity mode needs the Work IQ project connection ID.")
        # SDK 2.1.0 nests the ID under "work_iq_preview"; the service requires it flat.
        extra_tools.append({"type": "work_iq_preview", "project_connection_id": connection_id})
    tool = MCPTool(
        server_label="contoso-demo-tools",
        server_url=f"{base_url}/mcp",
        server_description="Authenticated synthetic Contoso Benefits demo systems. No real ServiceNow, Fabric or Microsoft 365 writes.",
        allowed_tools=tools,
        project_connection_id=connection_name,
        require_approval=MCPToolRequireApproval(
            always=MCPToolFilter(tool_names=list(spec.approval_tools)),
            never=MCPToolFilter(tool_names=[name for name in tools if name not in spec.approval_tools]),
        ),
    )
    return PromptAgentDefinition(
        model=model,
        instructions=instructions,
        tools=[tool, *extra_tools],
        reasoning=Reasoning(effort=REASONING_EFFORT),
    )


def configured_definition(spec: DemoSpec, model: str):
    base_url = remote_base_url(os.environ.get("CONTOSO_MOCK_BASE_URL", ""))
    connection = os.environ.get("CONTOSO_MCP_CONNECTION_NAME", MCP_CONNECTION_NAME)
    tool = None
    if knowledge_mode() == "foundry-iq":
        from agents.benefits.tools.knowledge import build_knowledge_tool
        from agents.shared.config import SEARCH_ENDPOINT

        if not SEARCH_ENDPOINT:
            raise ValueError(
                "Foundry IQ mode requires AZURE_AI_SEARCH_ENDPOINT and the setup step. "
                "Choose CONTOSO_KNOWLEDGE_MODE=mock explicitly to rehearse without Search."
            )
        tool = build_knowledge_tool(spec.scenario, SEARCH_ENDPOINT)
    work_iq = None
    work_iq_connection = os.environ.get("CONTOSO_WORKIQ_CONNECTION", "").strip()
    if spec.scenario == SUPPORT.scenario and work_iq_connection:
        if not work_iq_connection.startswith("/subscriptions/"):
            from agents.shared.config import ENDPOINT, RESOURCE_GROUP, SUBSCRIPTION_ID

            project = project_resource_id(ENDPOINT, SUBSCRIPTION_ID, RESOURCE_GROUP)
            work_iq_connection = f"{project}/connections/{work_iq_connection}"
        work_iq = (work_iq_connection, demo_accounts(os.environ.get("CONTOSO_DEMO_ACCOUNTS", "")))
    return definition(spec, model, base_url, connection, tool, work_iq)


class ApprovalRequiredError(RuntimeError):
    """A non-interactive caller must not silently approve or bypass a write."""


class ConsentRequiredError(RuntimeError):
    """A user-delegated tool (Work IQ) needs the user to sign in first."""

    def __init__(self, link: str | None):
        super().__init__(f"Sign-in required for a user-delegated tool. Open this link, sign in, then retry: {link}")
        self.link = link


def run_turn(
    client,
    spec: DemoSpec,
    version: str,
    query: str,
    *,
    previous_response_id: str | None = None,
    approve: Callable[[str, str], bool] | None = None,
    consent: Callable[[str | None], None] | None = None,
) -> tuple[str, str]:
    if not query.strip():
        raise ValueError("Enter a non-empty demo prompt.")
    client = client.with_options(timeout=180)
    request = {
        "input": query,
        "extra_body": {
            "agent_reference": {"type": "agent_reference", "name": spec.name, "version": version}
        },
    }
    if previous_response_id:
        request["previous_response_id"] = previous_response_id
    response = client.responses.create(**request)
    for _ in range(MAX_APPROVAL_ROUNDS):
        if response.status in {"failed", "incomplete", "cancelled"}:
            raise RuntimeError(f"Agent response {response.status}: {response.error or response.incomplete_details}")
        consents = [item for item in response.output if item.type == "oauth_consent_request"]
        if consents:
            link = getattr(consents[0], "consent_link", None)
            if consent is None:
                raise ConsentRequiredError(link)
            consent(link)
            response = client.responses.create(
                input=query, previous_response_id=response.id, extra_body=request["extra_body"]
            )
            continue
        approvals = [item for item in response.output if item.type == "mcp_approval_request"]
        failures = [item for item in response.output if item.type == "mcp_call" and item.error]
        if failures:
            raise RuntimeError(f"MCP tool failed: {failures[0].name}: {failures[0].error}")
        if not approvals:
            if not response.output_text:
                raise RuntimeError("The agent returned no text. Inspect the response in Foundry tracing.")
            return response.output_text, response.id
        if approve is None:
            raise ApprovalRequiredError(
                "User approval is required for: " + ", ".join(item.name for item in approvals)
                + ". Use Teams or the interactive --chat command; no write was auto-approved."
            )
        decisions = [
            {
                "type": "mcp_approval_response",
                "approval_request_id": item.id,
                "approve": approve(item.name, item.arguments),
            }
            for item in approvals
        ]
        response = client.responses.create(
            input=decisions,
            previous_response_id=response.id,
            extra_body=request["extra_body"],
        )
    raise RuntimeError("Too many MCP approval rounds; stop and inspect the agent/tool instructions.")


def build_handle(spec: DemoSpec) -> AgentHandle:
    from azure.core.exceptions import ResourceNotFoundError

    from agents.shared.config import get_clients

    project, client = get_clients()
    try:
        versions = list(project.agents.list_versions(agent_name=spec.name))
    except ResourceNotFoundError as exc:
        raise RuntimeError(f"Create {spec.name} with python -m agents.{spec.scenario}.create_and_invoke first.") from exc
    if not versions:
        raise RuntimeError(f"No versions of {spec.name}. Run its create_and_invoke command first.")
    version = str(max(versions, key=lambda item: int(item.version)).version)

    def invoke(query: str) -> str:
        return run_turn(client, spec, version, query)[0]

    return AgentHandle(scenario=spec.scenario, name=spec.name, version=version, invoke=invoke)


def _confirm(tool: str, arguments: str) -> bool:
    print(f"\nApproval requested: {tool}\n{arguments}")
    return input("Approve this MOCK action? [y/N] ").strip().lower() in {"y", "yes"}


def _sign_in(link: str | None) -> None:
    print(f"\nWork IQ needs you to sign in once. Open this link in a browser:\n{link}")
    input("Press Enter after the browser says you can close it... ")


def main(spec: DemoSpec) -> None:
    from agents.shared.config import MODEL_NAME, get_clients

    parser = argparse.ArgumentParser(description=f"Create/invoke {spec.title}; publishing is a separate step.")
    parser.add_argument("--create-only", action="store_true", help="Create a version without invoking it.")
    parser.add_argument("--chat", action="store_true", help="Keep a multi-turn conversation with explicit write approvals.")
    args = parser.parse_args()
    if args.create_only and args.chat:
        parser.error("--create-only and --chat are mutually exclusive.")
    agent_definition = configured_definition(spec, os.environ.get("CONTOSO_MODEL_DEPLOYMENT_NAME") or MODEL_NAME)
    project, client = get_clients()
    agent = project.agents.create_version(
        agent_name=spec.name,
        definition=agent_definition,
        description=f"{spec.title}. Synthetic business data only; mock writes require approval.",
        metadata={"scenario": spec.scenario, "data": "synthetic", "surface": "teams-m365"},
    )
    print(f"Created {spec.name} version {agent.version}. A published agent that serves @latest uses it immediately.")
    if args.create_only:
        return
    if args.chat:
        previous_id = None
        print("Use /exit to stop. All Contoso Benefits systems are simulated.")
        while True:
            query = input("\nYou: ").strip()
            if query == "/exit":
                break
            if not query:
                print("Enter a prompt or /exit.")
                continue
            answer, previous_id = run_turn(
                client, spec, str(agent.version), query,
                previous_response_id=previous_id, approve=_confirm, consent=_sign_in,
            )
            print(f"\n{answer}")
    else:
        for query in spec.queries:
            print(f"\nUser: {query}")
            answer, _ = run_turn(client, spec, str(agent.version), query, consent=_sign_in)
            print(f"\n{answer}")
    print("\nTest this version in Foundry, then Publish > Teams and Microsoft 365 Copilot > Just you.")
