"""Foundry IQ for scenario 08: indexed SharePoint knowledge sources and knowledge bases.

    python -m agents.asset_management.08_rfp_copilot.knowledge_setup            # create/update + wait for ingestion
    python -m agents.asset_management.08_rfp_copilot.knowledge_setup --status   # ingestion status only
    python -m agents.asset_management.08_rfp_copilot.knowledge_setup --test "What is the ESG policy?"

Two knowledge bases with separate ownership (separation of duties):

* ``woodgrove-rfp-library-kb``  -> the RFP team's SharePoint site (approved content)
* ``woodgrove-compliance-kb``   -> the Marketing Compliance site (policy + disclosures)

Each uses an *indexed* SharePoint knowledge source: Azure AI Search ingests the
site's document library with the read-only indexer app, so retrieval works for
agents published to Teams (no end-user token needed at query time). Each knowledge
base is exposed to agents as the ``knowledge_base_retrieve`` MCP tool through a
RemoteTool project connection that authenticates with the project managed identity.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass

import requests
from azure.identity import DefaultAzureCredential

from .config import (
    COMPLIANCE_KB_NAME,
    KNOWLEDGE_SUFFIX,
    RFP_KB_NAME,
    account_name,
    env,
    project_resource_id,
    require,
    search_endpoint,
)

SEARCH_API = "2026-08-01-preview"
EMBEDDING_DEPLOYMENT = "text-embedding-3-small"


@dataclass(frozen=True)
class Knowledge:
    key: str
    source: str
    base: str
    connection: str
    site_env: str
    description: str
    retrieval_instructions: str


KNOWLEDGE = {
    "rfp-library": Knowledge(
        key="rfp-library",
        source=f"woodgrove-rfp-library-ks{KNOWLEDGE_SUFFIX}",
        base=RFP_KB_NAME,
        connection="woodgrove-rfp-library-kb-mcp",
        site_env="WOODGROVE_SP_SITE_URL_RFP_LIBRARY",
        description=(
            "Woodgrove Asset Management approved RFP/DDQ content from the RFP team's SharePoint site: "
            "firm overview, investment processes, ESG and stewardship, risk, BCP/cyber, answer library, bios."
        ),
        retrieval_instructions="Prefer the Approved DDQ Answer Library for standard questions; cite document titles.",
    ),
    "compliance": Knowledge(
        key="compliance",
        source=f"woodgrove-compliance-ks{KNOWLEDGE_SUFFIX}",
        base=COMPLIANCE_KB_NAME,
        connection="woodgrove-compliance-kb-mcp",
        site_env="WOODGROVE_SP_SITE_URL_COMPLIANCE",
        description=(
            "Woodgrove Marketing Compliance SharePoint site: Marketing and RFP Communications Policy "
            "(COMP-MKT-07 rules R1-R12) and the Standard Disclosures Library (D-01 to D-07)."
        ),
        retrieval_instructions="Return the exact rule ids (R1-R12) and disclosure ids (D-01 to D-07) with their text.",
    ),
}


def mcp_endpoint(base: str) -> str:
    return f"{search_endpoint()}/knowledgebases/{base}/mcp?api-version={SEARCH_API}"


def build_knowledge_tool(key: str):
    """The MCP tool an agent uses to query one knowledge base (server-side, no approval)."""
    from azure.ai.projects.models import MCPTool

    item = KNOWLEDGE[key]
    return MCPTool(
        server_label=item.base.replace("-", "_"),
        server_url=mcp_endpoint(item.base),
        server_description=item.description,
        require_approval="never",
        allowed_tools=["knowledge_base_retrieve"],
        project_connection_id=item.connection,
    )


class Search:
    def __init__(self, credential):
        self.credential = credential

    def _headers(self) -> dict:
        token = self.credential.get_token("https://search.azure.com/.default").token
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def call(self, method: str, path: str, body: dict | None = None, ok=(200, 201, 204)) -> dict:
        response = requests.request(
            method, f"{search_endpoint()}{path}?api-version={SEARCH_API}", headers=self._headers(), json=body, timeout=120
        )
        if response.status_code not in ok:
            raise RuntimeError(f"Search {method} {path} -> {response.status_code}: {response.text[:800]}")
        return response.json() if response.content else {}


def _connection_string(site_url: str) -> str:
    return (
        f"SharePointOnlineEndpoint={site_url};ApplicationId={require('WOODGROVE_SP_INDEXER_CLIENT_ID')};"
        f"ApplicationSecret={require('WOODGROVE_SP_INDEXER_CLIENT_SECRET')};TenantId={require('WOODGROVE_SP_TENANT_ID')}"
    )


def ensure_source(search: Search, item: Knowledge) -> None:
    body = {
        "name": item.source,
        "kind": "indexedSharePoint",
        "description": item.description,
        "indexedSharePointParameters": {
            "connectionString": _connection_string(require(item.site_env)),
            "containerName": "defaultSiteLibrary",
            "query": None,
            "ingestionParameters": {
                "identity": None,
                "embeddingModel": {
                    "kind": "azureOpenAI",
                    "azureOpenAIParameters": {
                        "deploymentId": EMBEDDING_DEPLOYMENT,
                        "modelName": EMBEDDING_DEPLOYMENT,
                        "resourceUri": f"https://{account_name()}.openai.azure.com",
                    },
                },
                "chatCompletionModel": None,
                "disableImageVerbalization": True,
                "ingestionPermissionOptions": [],
                "contentExtractionMode": "minimal",
            },
        },
    }
    search.call("PUT", f"/knowledgesources/{item.source}", body)
    print(f"==> knowledge source {item.source} (indexed SharePoint) <- {require(item.site_env)}")


def ensure_base(search: Search, item: Knowledge) -> None:
    body = {
        "name": item.base,
        "description": item.description,
        "knowledgeSources": [{"name": item.source}],
        # Extractive retrieval: the agent reasons over grounded passages; no planning LLM needed
        # (which is also why retrievalInstructions are not set: they require a model).
        "retrievalReasoningEffort": {"kind": "minimal"},
        "outputMode": "extractiveData",
    }
    search.call("PUT", f"/knowledgebases/{item.base}", body)
    print(f"==> knowledge base {item.base}")


def ensure_connection(credential, item: Knowledge) -> None:
    token = credential.get_token("https://management.azure.com/.default").token
    url = f"https://management.azure.com{project_resource_id()}/connections/{item.connection}?api-version=2025-10-01-preview"
    body = {
        "properties": {
            "category": "RemoteTool",
            "authType": "ProjectManagedIdentity",
            "target": mcp_endpoint(item.base),
            "isSharedToAll": True,
            "audience": "https://search.azure.com/",
            "metadata": {"ApiType": "Azure", "scenario": "woodgrove-rfp-demo"},
        }
    }
    response = requests.put(url, headers={"Authorization": f"Bearer {token}"}, json=body, timeout=60)
    if response.status_code >= 400:
        raise RuntimeError(f"Connection {item.connection} -> {response.status_code}: {response.text[:600]}")
    print(f"==> project connection {item.connection} (RemoteTool, project managed identity)")


def status(search: Search, item: Knowledge) -> dict:
    return search.call("GET", f"/knowledgesources/{item.source}/status")


def wait_for_ingestion(search: Search, item: Knowledge, timeout: int = 900) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = status(search, item)
        last = state.get("lastSynchronizationState") or {}
        current = state.get("currentSynchronizationState") or {}
        if last.get("endTime"):
            processed = last.get("itemsUpdatesProcessed", last.get("itemUpdatesProcessed"))
            print(f"    {item.source}: done processed={processed} failed={last.get('itemsUpdatesFailed')}")
            if last.get("itemsUpdatesFailed"):
                print(json.dumps(state, indent=2)[:2000])
            return
        processed = current.get("itemsUpdatesProcessed", current.get("itemUpdatesProcessed"))
        print(f"    {item.source}: {state.get('synchronizationStatus')} processed={processed}")
        time.sleep(20)
    raise TimeoutError(f"Ingestion for {item.source} did not finish within {timeout}s.")


def retrieve(search: Search, item: Knowledge, question: str) -> dict:
    body = {"intents": [{"type": "semantic", "search": question}], "includeActivity": False}
    return search.call("POST", f"/knowledgebases/{item.base}/retrieve", body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--test", metavar="QUESTION")
    parser.add_argument("--only", choices=sorted(KNOWLEDGE))
    args = parser.parse_args()

    credential = DefaultAzureCredential()
    search = Search(credential)
    items = [KNOWLEDGE[args.only]] if args.only else list(KNOWLEDGE.values())
    if args.status:
        for item in items:
            print(json.dumps(status(search, item), indent=2)[:3000])
        return
    if args.test:
        for item in items:
            result = retrieve(search, item, args.test)
            print(f"--- {item.base}")
            print(json.dumps(result, indent=2)[:3000])
        return
    for item in items:
        ensure_source(search, item)
        ensure_base(search, item)
        ensure_connection(credential, item)
    for item in items:
        wait_for_ingestion(search, item)
    print("==> Foundry IQ ready. Next: python -m agents.asset_management.08_rfp_copilot.connections")


if __name__ == "__main__":
    main()
