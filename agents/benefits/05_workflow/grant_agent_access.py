"""Grant each hosted agent its own least-privilege data access.

Every Foundry hosted agent gets its own Entra identity (``instance_identity``),
so the grants below are deliberately *not* uniform:

* the rules and precedent analysts read the knowledge index, so they get
  ``Search Index Data Reader`` on the search service;
* the exposure analyst reads bundled CSV figures and is granted nothing - it
  cannot reach the knowledge index even if its instructions told it to;
* the two writers receive no data-plane role at all.

That asymmetry is the point: identity, authorization and blast radius are
per agent, not per application.

Run after ``deploy_agents.py``::

    python -m agents.benefits.05_workflow.grant_agent_access
    python -m agents.benefits.05_workflow.grant_agent_access --show
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

from agents.shared.aca_connection import AZ, require_env
from agents.shared.config import get_clients

SEARCH_INDEX_DATA_READER = "Search Index Data Reader"

# agent name -> roles on the search service (empty tuple means no data-plane access)
GRANTS: dict[str, tuple[str, ...]] = {
    "contoso-desk-rules-analyst": (SEARCH_INDEX_DATA_READER,),
    "contoso-desk-precedent-analyst": (SEARCH_INDEX_DATA_READER,),
    "contoso-desk-exposure-analyst": (),
    "contoso-desk-escalation-writer": (),
    "contoso-desk-watch-note-writer": (),
}


def _az_json(args: list[str]) -> object:
    result = subprocess.run(
        [AZ, *args, "--output", "json"],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        print(f"  ERROR: az {' '.join(args)}\n{result.stderr.strip()}", file=sys.stderr)
        sys.exit(1)
    return json.loads(result.stdout or "null")


def search_scope() -> str:
    subscription = require_env("AZURE_SUBSCRIPTION_ID")
    group = require_env("AZURE_RESOURCE_GROUP")
    services = _az_json(["search", "service", "list", "--resource-group", group])
    if not services:
        print(f"  ERROR: no search service in {group}.", file=sys.stderr)
        sys.exit(1)
    name = services[0]["name"]
    return (
        f"/subscriptions/{subscription}/resourceGroups/{group}"
        f"/providers/Microsoft.Search/searchServices/{name}"
    )


def agent_principals(project_client) -> dict[str, str]:
    principals: dict[str, str] = {}
    for name in GRANTS:
        try:
            agent = project_client.agents.get(agent_name=name)
        except Exception:  # noqa: BLE001 - not deployed yet
            print(f"  {name}: not registered, skipping")
            continue
        identity = (agent.get("instance_identity") or {}) if hasattr(agent, "get") else {}
        principal = identity.get("principal_id")
        if principal:
            principals[name] = principal
        else:
            print(f"  {name}: no instance identity yet")
    return principals


def assign(principal_id: str, role: str, scope: str) -> None:
    existing = _az_json([
        "role", "assignment", "list",
        "--assignee", principal_id, "--role", role, "--scope", scope,
    ])
    if existing:
        print(f"    already has {role}")
        return
    _az_json([
        "role", "assignment", "create",
        "--assignee-object-id", principal_id,
        "--assignee-principal-type", "ServicePrincipal",
        "--role", role, "--scope", scope,
    ])
    print(f"    granted {role}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Per-agent least-privilege grants.")
    parser.add_argument("--show", action="store_true", help="Report identities and roles, change nothing.")
    args = parser.parse_args()

    project_client, _ = get_clients()
    scope = search_scope()
    principals = agent_principals(project_client)

    print("=" * 78)
    print("Per-agent identities and data-plane access")
    print("=" * 78)

    for name, roles in GRANTS.items():
        principal = principals.get(name)
        if not principal:
            continue
        print(f"\n{name}\n  principal {principal}")
        if not roles:
            print("    no data-plane role by design")
            continue
        for role in roles:
            if args.show:
                held = _az_json([
                    "role", "assignment", "list",
                    "--assignee", principal, "--role", role, "--scope", scope,
                ])
                print(f"    {role}: {'yes' if held else 'MISSING'}")
            else:
                assign(principal, role, scope)


if __name__ == "__main__":
    main()
