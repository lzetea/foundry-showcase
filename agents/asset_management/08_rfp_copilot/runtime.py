"""Invoke scenario 08 agents through the Foundry Responses API, with explicit write approvals.

Used by the CLI chat (Teams fallback), the shared trace/evaluate adapters and the smoke test.
Writes (``save_rfp_draft``) are never auto-approved: non-interactive callers get an
:class:`ApprovalRequiredError` unless they pass an ``approve`` callback.
"""

from __future__ import annotations

import json
from typing import Callable

MAX_APPROVAL_ROUNDS = 5


class ApprovalRequiredError(RuntimeError):
    """A write needs a human decision; nothing was approved automatically."""


def latest_version(project, agent_name: str) -> str:
    versions = list(project.agents.list_versions(agent_name=agent_name))
    if not versions:
        raise RuntimeError(f"No versions of {agent_name}. Run python -m agents.asset_management.08_rfp_copilot.create_agents first.")
    return str(max(versions, key=lambda item: int(item.version)).version)


def run_turn(
    client,
    agent_name: str,
    version: str | None,
    query: str,
    *,
    previous_response_id: str | None = None,
    approve: Callable[[str, str], bool] | None = None,
    timeout: float = 300,
) -> tuple[str, str, list[dict]]:
    """Run one user turn. Returns ``(answer, response_id, tool_calls)``."""
    if not query.strip():
        raise ValueError("Enter a non-empty prompt.")
    client = client.with_options(timeout=timeout)
    reference = {"type": "agent_reference", "name": agent_name}
    if version:
        reference["version"] = version
    extra_body = {"agent_reference": reference}
    request = {"input": query, "extra_body": extra_body}
    if previous_response_id:
        request["previous_response_id"] = previous_response_id
    response = client.responses.create(**request)
    calls: list[dict] = []
    for _ in range(MAX_APPROVAL_ROUNDS):
        if response.status in {"failed", "incomplete", "cancelled"}:
            raise RuntimeError(f"Agent response {response.status}: {response.error or response.incomplete_details}")
        calls.extend(_tool_calls(response))
        approvals = [item for item in response.output if item.type == "mcp_approval_request"]
        if not approvals:
            return response.output_text or "", response.id, calls
        if approve is None:
            raise ApprovalRequiredError(
                "Human approval is required for: " + ", ".join(item.name for item in approvals)
                + ". Use Teams or the interactive chat; no write was auto-approved."
            )
        decisions = [
            {"type": "mcp_approval_response", "approval_request_id": item.id, "approve": approve(item.name, item.arguments)}
            for item in approvals
        ]
        response = client.responses.create(input=decisions, previous_response_id=response.id, extra_body=extra_body)
    raise RuntimeError("Too many approval rounds; inspect the agent instructions.")


def _tool_calls(response) -> list[dict]:
    calls = []
    for item in response.output:
        kind = getattr(item, "type", "")
        if kind in {"mcp_call", "a2a_call", "a2a_preview_call", "function_call"} or kind.endswith("_call"):
            calls.append(
                {
                    "type": kind,
                    "name": getattr(item, "name", None) or getattr(item, "server_label", None),
                    "server": getattr(item, "server_label", None),
                    "error": getattr(item, "error", None),
                }
            )
    return calls


def confirm_in_terminal(tool: str, arguments: str) -> bool:
    try:
        pretty = json.dumps(json.loads(arguments), indent=2)[:2000]
    except (TypeError, ValueError):
        pretty = str(arguments)[:2000]
    print(f"\n[approval requested] {tool}\n{pretty}")
    return input("Approve this write to the synthetic RFP workspace? [y/N] ").strip().lower() in {"y", "yes"}
