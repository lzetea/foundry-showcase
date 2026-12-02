"""Create or version the scenario 08 Foundry agents.

    python -m agents.asset_management.08_rfp_copilot.create_agents                  # compliance reviewer + orchestrator (v2)
    python -m agents.asset_management.08_rfp_copilot.create_agents --variant v1     # baseline orchestrator (no compliance gate)
    python -m agents.asset_management.08_rfp_copilot.create_agents --only orchestrator
    python -m agents.asset_management.08_rfp_copilot.create_agents --esg            # also the live-build fallback agent

Each run creates a new version. Evaluate v1 vs v2 with ``python -m agents.asset_management.08_rfp_copilot.evaluate``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .config import (
    ANALYTICS_A2A_CONNECTION_NAME,
    COMPLIANCE_A2A_CONNECTION_NAME,
    COMPLIANCE_NAME,
    ESG_SPECIALIST_NAME,
    MCP_CONNECTION_NAME,
    MCP_SERVER_LABEL,
    ORCHESTRATOR_NAME,
    READ_TOOLS,
    WRITE_TOOLS,
    get_project_client,
    orchestrator_model,
    require,
    specialist_model,
)
from .knowledge_setup import build_knowledge_tool

INSTRUCTIONS = Path(__file__).resolve().parent / "instructions"

VARIANTS = {
    "v1": {
        "compliance_team": "",
        "compliance_workflow": "4. Check your draft for accuracy before presenting it.\n",
        "compliance_present": "",
        "compliance_save": "",
        "compliance_rules": "",
    },
    "v2": {
        "compliance_team": (
            "4. **Compliance Reviewer agent (A2A, owned by Marketing Compliance)** — mandatory review of\n"
            "   every drafted answer before you present it as final.\n"
        ),
        "compliance_workflow": (
            "4. Send all drafted answers to the Compliance Reviewer agent in one request: the fund, the\n"
            "   consultant, each draft, and the source (system, document or agent) of every figure.\n"
            "   Use the reviewer's **Revised answer** as the final text. Call the reviewer once per user\n"
            "   request; re-submit only if it returned \"needs changes\" for missing facts you then fetched.\n"
        ),
        "compliance_present": (
            ", and **Compliance review:** the reviewer's final outcome, the rule ids it flagged and how\n"
            "   each was resolved (never report a better outcome than the reviewer gave). End with a\n"
            "   **Disclosures** section containing the full text of every disclosure the reviewer required"
        ),
        "compliance_save": " and `compliance_review` (status and notes from the reviewer)",
        "compliance_rules": (
            "- Draft to policy COMP-MKT-07 from the start: show gross and net returns together with equal\n"
            "  prominence; name the benchmark and show its return for each period; state the net-of-fee\n"
            "  basis; give the source system and as-of date of every figure; for risk statistics state the\n"
            "  window, basis (net or gross), benchmark and methodology; no promissory language or superlatives.\n"
            "- Fee answers always state the account minimum, that fees are subject to the investment\n"
            "  management agreement, and whether they are negotiable (R12). Holdings, AUM and stewardship\n"
            "  figures always carry their as-of date or year and their source.\n"
            "- Every answer containing a figure or an ESG/stewardship claim goes through the Compliance\n"
            "  Reviewer, even short or internal questions. In **Sources**, name each agent consulted\n"
            "  (Portfolio Analytics agent, Compliance Reviewer agent) next to the systems and documents.\n"
        ),
    },
}

COMPLIANCE_CARD = {
    "description": "Reviews draft RFP/DDQ answers against Woodgrove's marketing communications policy and returns required edits and disclosures.",
    "version": "1.0",
    "skills": [
        {
            "id": "marketing-review",
            "name": "Marketing review of RFP/DDQ answers",
            "description": "Checks performance presentation, risk statistics, fee quotes and claims against policy COMP-MKT-07; returns outcome, findings, required disclosures and a revised answer.",
            "tags": ["compliance", "marketing rule", "disclosures", "RFP", "DDQ"],
            "examples": ["Review this draft performance answer for the Harborview Global Equity Fund: ..."],
        }
    ],
}


def orchestrator_instructions(variant: str) -> str:
    template = (INSTRUCTIONS / "orchestrator.md").read_text(encoding="utf-8")
    return template.format(**VARIANTS[variant])


def _connection_id(project, name: str) -> str:
    return project.connections.get(name).id


def fund_data_tool():
    from azure.ai.projects.models import MCPTool, MCPToolFilter, MCPToolRequireApproval

    return MCPTool(
        server_label=MCP_SERVER_LABEL,
        server_url=require("WOODGROVE_MCP_SERVER_URL"),
        server_description="Woodgrove fund data and RFP workspace, exposed as MCP by the API gateway (synthetic data).",
        allowed_tools=[*READ_TOOLS, *WRITE_TOOLS],
        project_connection_id=MCP_CONNECTION_NAME,
        require_approval=MCPToolRequireApproval(
            always=MCPToolFilter(tool_names=list(WRITE_TOOLS)),
            never=MCPToolFilter(tool_names=list(READ_TOOLS)),
        ),
    )


def a2a_tool(project, connection_name: str):
    from azure.ai.projects.models import A2AProtocolVersion, A2ATool

    return A2ATool(a2a_version=A2AProtocolVersion.V1_0, project_connection_id=_connection_id(project, connection_name))


def _reasoning():
    from azure.ai.projects.models import Reasoning

    return Reasoning(effort="low")


def create_compliance_agent(project) -> str:
    from azure.ai.projects.models import PromptAgentDefinition

    agent = project.agents.create_version(
        agent_name=COMPLIANCE_NAME,
        definition=PromptAgentDefinition(
            model=specialist_model(),
            instructions=(INSTRUCTIONS / "compliance_reviewer.md").read_text(encoding="utf-8"),
            tools=[build_knowledge_tool("compliance")],
            reasoning=_reasoning(),
        ),
        description="Marketing Review agent: checks RFP/DDQ drafts against policy COMP-MKT-07 (synthetic).",
        metadata={"scenario": "08_rfp_copilot", "owner": "Marketing Compliance", "data": "synthetic"},
    )
    print(f"==> {COMPLIANCE_NAME} version {agent.version}")
    enable_incoming_a2a(project, COMPLIANCE_NAME, COMPLIANCE_CARD)
    return str(agent.version)


def enable_incoming_a2a(project, agent_name: str, card: dict) -> None:
    """Expose the agent over A2A (agent card + endpoint protocols); see enable-agent-to-agent-endpoint."""
    from azure.core.exceptions import HttpResponseError

    body = {"agent_card": card, "agent_endpoint": {"protocols": ["responses", "a2a"]}}
    try:
        project.agents.update_details(agent_name, body=body)
    except HttpResponseError as exc:
        # Newer API shape: per-protocol configuration instead of a protocol list.
        print(f"    protocol list rejected ({exc.status_code}); retrying with protocol_configuration")
        body["agent_endpoint"] = {"protocol_configuration": {"responses": {}, "a2a": {}}}
        project.agents.update_details(agent_name, body=body)
    print(f"==> incoming A2A enabled for {agent_name}")


def create_orchestrator(project, variant: str) -> str:
    from azure.ai.projects.models import PromptAgentDefinition

    tools = [build_knowledge_tool("rfp-library"), fund_data_tool(), a2a_tool(project, ANALYTICS_A2A_CONNECTION_NAME)]
    if variant == "v2":
        tools.append(a2a_tool(project, COMPLIANCE_A2A_CONNECTION_NAME))
    agent = project.agents.create_version(
        agent_name=ORCHESTRATOR_NAME,
        definition=PromptAgentDefinition(
            model=orchestrator_model(),
            instructions=orchestrator_instructions(variant),
            tools=tools,
            reasoning=_reasoning(),
        ),
        description=f"Woodgrove RFP & DDQ Assistant ({variant}): orchestrates Foundry IQ, MCP fund data and A2A agents (synthetic).",
        metadata={"scenario": "08_rfp_copilot", "variant": variant, "surface": "teams-m365", "data": "synthetic"},
    )
    print(f"==> {ORCHESTRATOR_NAME} version {agent.version} ({variant})")
    return str(agent.version)


def create_esg_specialist(project) -> str:
    from azure.ai.projects.models import PromptAgentDefinition

    agent = project.agents.create_version(
        agent_name=ESG_SPECIALIST_NAME,
        definition=PromptAgentDefinition(
            model=specialist_model(),
            instructions=(INSTRUCTIONS / "esg_specialist.md").read_text(encoding="utf-8"),
            tools=[build_knowledge_tool("rfp-library")],
        ),
        description="Live-build reference: ESG/stewardship DDQ specialist grounded on SharePoint (synthetic).",
        metadata={"scenario": "08_rfp_copilot", "data": "synthetic"},
    )
    print(f"==> {ESG_SPECIALIST_NAME} version {agent.version}")
    return str(agent.version)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--variant", choices=sorted(VARIANTS), default="v2")
    parser.add_argument("--only", choices=["compliance", "orchestrator"])
    parser.add_argument("--esg", action="store_true")
    args = parser.parse_args()

    project = get_project_client()
    if args.only in (None, "compliance"):
        create_compliance_agent(project)
    if args.only in (None, "orchestrator"):
        create_orchestrator(project, args.variant)
    if args.esg:
        create_esg_specialist(project)
    print("==> Test: python -m agents.asset_management.08_rfp_copilot.chat")


if __name__ == "__main__":
    main()
