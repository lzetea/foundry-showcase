"""Project connections for the scenario 08 tools and agents (idempotent).

    python -m agents.asset_management.08_rfp_copilot.connections

* ``woodgrove-fund-data-mcp``          RemoteTool -> APIM MCP server (APIM subscription key)
* ``woodgrove-analytics-a2a`` RemoteA2A  -> external LangChain agent (x-api-key)
* ``woodgrove-compliance-a2a``         RemoteA2A  -> Foundry compliance agent's A2A endpoint
                                 (project managed identity, audience https://ai.azure.com)

Secrets are read from APIM / .env and stored only in the connections; nothing is printed.
Set ``WOODGROVE_ANALYTICS_A2A_URL`` to the Control Plane proxy URL after registering the
LangChain agent as a custom agent, then re-run to route A2A traffic through the AI gateway.
"""

from __future__ import annotations

import requests
from azure.identity import DefaultAzureCredential

from .config import (
    ANALYTICS_A2A_CONNECTION_NAME,
    COMPLIANCE_A2A_CONNECTION_NAME,
    COMPLIANCE_NAME,
    MCP_CONNECTION_NAME,
    env,
    project_endpoint,
    project_resource_id,
    require,
)
from .deploy import apim_subscription_key

API_VERSION = "2025-10-01-preview"


def put_connection(credential, name: str, properties: dict) -> None:
    token = credential.get_token("https://management.azure.com/.default").token
    url = f"https://management.azure.com{project_resource_id()}/connections/{name}?api-version={API_VERSION}"
    body = {"properties": {"isSharedToAll": True, **properties, "metadata": {"ApiType": "Azure", "scenario": "woodgrove-rfp-demo"}}}
    response = requests.put(url, headers={"Authorization": f"Bearer {token}"}, json=body, timeout=60)
    if response.status_code >= 400:
        raise RuntimeError(f"Connection {name} -> {response.status_code}: {response.text[:600]}")
    print(f"==> connection {name} ({properties['category']}, {properties['authType']})")


def compliance_a2a_url() -> str:
    return f"{project_endpoint()}/agents/{COMPLIANCE_NAME}/endpoint/protocols/a2a"


def analytics_a2a_url() -> str:
    return env("WOODGROVE_ANALYTICS_A2A_URL") or require("WOODGROVE_ANALYTICS_URL")


def main() -> None:
    credential = DefaultAzureCredential()
    put_connection(
        credential,
        MCP_CONNECTION_NAME,
        {
            "category": "RemoteTool",
            "authType": "CustomKeys",
            "target": require("WOODGROVE_MCP_SERVER_URL"),
            "credentials": {"keys": {"Ocp-Apim-Subscription-Key": apim_subscription_key()}},
        },
    )
    put_connection(
        credential,
        ANALYTICS_A2A_CONNECTION_NAME,
        {
            "category": "RemoteA2A",
            "group": "ServicesAndApps",
            "authType": "CustomKeys",
            "target": analytics_a2a_url(),
            "credentials": {"keys": {"x-api-key": require("WOODGROVE_ANALYTICS_API_KEY")}},
        },
    )
    put_connection(
        credential,
        COMPLIANCE_A2A_CONNECTION_NAME,
        {
            "category": "RemoteA2A",
            "group": "ServicesAndApps",
            "authType": "ProjectManagedIdentity",
            "target": compliance_a2a_url(),
            "audience": "https://ai.azure.com",
            "credentials": {},
        },
    )
    print("==> Connections ready. Next: python -m agents.asset_management.08_rfp_copilot.create_agents")


if __name__ == "__main__":
    main()
