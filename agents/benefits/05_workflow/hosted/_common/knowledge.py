"""Knowledge retrieval over the desk's synthetic Contoso Benefits demo corpus.

Staged into each analyst image at build time by ``deploy_agents.py``.

Queries the Azure AI Search index directly rather than the knowledge base's
``knowledge_base_retrieve`` MCP tool: that tool is brokered by Foundry
server-side through a ProjectManagedIdentity connection and rejects a token
presented by a container. Same index, same documents, same citations.
"""

import json
import os

from agent_framework import tool
from azure.identity import DefaultAzureCredential

SEARCH_ENDPOINT = os.environ.get("AZURE_AI_SEARCH_ENDPOINT", "").rstrip("/")
INDEX_NAME = os.environ.get("KNOWLEDGE_INDEX_NAME", "contoso-desk-knowledge")
SEMANTIC_CONFIG_NAME = os.environ.get("KNOWLEDGE_SEMANTIC_CONFIG", "default-semantic")

_credential = DefaultAzureCredential()


@tool(approval_mode="never_require")
def search_knowledge(query: str) -> str:
    """Search the Contoso Benefits scheme dossiers, precedent memos, playbooks and legal opinions.

    Pass a natural-language question. Returns JSON passages, each with the
    document it came from so it can be cited.
    """
    if not SEARCH_ENDPOINT:
        return json.dumps({"error": "AZURE_AI_SEARCH_ENDPOINT is not configured."})

    from azure.search.documents import SearchClient

    client = SearchClient(
        endpoint=SEARCH_ENDPOINT, index_name=INDEX_NAME, credential=_credential
    )
    hits = client.search(
        search_text=query,
        query_type="semantic",
        semantic_configuration_name=SEMANTIC_CONFIG_NAME,
        top=5,
    )
    passages = [
        {"document": h["source"], "section": h["title"], "content": h["content"]}
        for h in hits
    ]
    return json.dumps(passages, ensure_ascii=False)
