"""Explicit bootstrap of tool connections and optional real Foundry IQ indexes."""

from __future__ import annotations

import argparse
import os

import requests

from agents.benefits.common import (
    MCP_CONNECTION_NAME,
    SPECS,
    knowledge_mode,
    project_resource_id,
    remote_base_url,
)

from .knowledge import ensure_knowledge_base, mcp_endpoint, names
from .server import Settings


def put_connection(credential, project_id: str, name: str, properties: dict) -> None:
    if not name or "/" in name or "?" in name or "#" in name:
        raise ValueError("Connection name must be a single non-empty resource-name segment.")
    token = credential.get_token("https://management.azure.com/.default").token
    response = requests.put(
        f"https://management.azure.com{project_id}/connections/{name}?api-version=2025-10-01-preview",
        headers={"Authorization": f"Bearer {token}"},
        json={"properties": properties},
        timeout=60,
    )
    response.raise_for_status()


def verify_tool_service(base_url: str, api_key: str) -> None:
    health = requests.get(f"{base_url}/healthz", timeout=30)
    health.raise_for_status()
    if health.json().get("service") != "contoso-demo-tools":
        raise RuntimeError("The configured public endpoint is not the Contoso Benefits demo tool service.")
    response = requests.post(
        f"{base_url}/mcp",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": "setup-check", "method": "tools/list", "params": {}},
        timeout=30,
    )
    response.raise_for_status()
    body = response.json()
    if "error" in body:
        raise RuntimeError(f"Tool-service readiness check failed: {body['error']}")
    actual = {tool["name"] for tool in body.get("result", {}).get("tools", [])}
    expected = {name for spec in SPECS.values() for name in spec.tools}
    if actual != expected:
        raise RuntimeError(f"Tool catalog mismatch. Missing: {sorted(expected - actual)}; extra: {sorted(actual - expected)}")


def main() -> None:
    from agents.shared.config import ENDPOINT, RESOURCE_GROUP, SEARCH_ENDPOINT, SUBSCRIPTION_ID, get_credential

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=list(SPECS), help="Set up one knowledge base instead of both.")
    args = parser.parse_args()
    settings = Settings.from_env()
    base_url = remote_base_url(settings.base_url)
    mode = knowledge_mode()
    if mode == "foundry-iq" and not SEARCH_ENDPOINT:
        parser.error("Foundry IQ mode requires AZURE_AI_SEARCH_ENDPOINT. Use mock mode explicitly if unavailable.")
    project_id = project_resource_id(ENDPOINT, SUBSCRIPTION_ID, RESOURCE_GROUP)
    verify_tool_service(base_url, settings.api_key)
    credential = get_credential()
    connection_name = os.environ.get("CONTOSO_MCP_CONNECTION_NAME", MCP_CONNECTION_NAME)
    put_connection(
        credential,
        project_id,
        connection_name,
        {
            "category": "RemoteTool",
            "authType": "CustomKeys",
            "target": f"{base_url}/mcp",
            "isSharedToAll": True,
            "credentials": {"keys": {"Authorization": f"Bearer {settings.api_key}"}},
            "metadata": {"ApiType": "Azure", "scenario": "contoso-synthetic-demo"},
        },
    )
    print(f"Configured authenticated MCP connection {connection_name}. No secrets printed.")
    if mode == "mock":
        print("MOCK knowledge mode: no Foundry IQ/Search resources were created.")
        return
    for scenario in [args.scenario] if args.scenario else SPECS:
        ensure_knowledge_base(scenario, SEARCH_ENDPOINT, base_url, credential)
        put_connection(
            credential,
            project_id,
            names(scenario)["connection"],
            {
                "category": "RemoteTool",
                "authType": "ProjectManagedIdentity",
                "target": mcp_endpoint(scenario, SEARCH_ENDPOINT),
                "isSharedToAll": True,
                "audience": "https://search.azure.com/",
                "metadata": {"ApiType": "Azure"},
            },
        )
        print(f"Ready: {names(scenario)['base']}. Verify Search permissions for the published agent identity.")


if __name__ == "__main__":
    main()
