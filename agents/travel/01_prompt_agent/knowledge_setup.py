"""
Foundry IQ knowledge base for the Contoso Travel prompt agent (scenario 01).

Scenario 01 grounds its answers on three complementary modalities:

* **function tools** (structured CSV inventory) — "what's bookable"
* **web search** (live public web via Bing) — "what's happening right now"
* **this Foundry IQ knowledge base** (unstructured Contoso docs) — "what should
  I know" (destination guides, seasons, tips, currency, company/service overview)

This module owns the *knowledge* modality end to end:

``build_knowledge_tool()``
    Returns the ``MCPTool`` that :mod:`agent_def` wires into the agent so the
    model can call the ``knowledge_base_retrieve`` tool at run time. Cheap;
    imports nothing heavy.

``ensure_knowledge_base()``
    Idempotent one-time bootstrap run after ``azd up``:

    1. Build a search index from ``data/contoso-travel/md/*.md`` (keyword +
       semantic ranking; no vectors, because the sandbox deploys no embedding
       model).
    2. Register it as a Foundry IQ **knowledge source**
       (``SearchIndexKnowledgeSource``).
    3. Wrap it in a **knowledge base** (agentic retrieval, extractive output).
    4. Create the **RemoteTool project connection** the agent's MCP tool
       authenticates through (project managed identity -> Azure AI Search).

    ``create_and_invoke.py`` calls this before creating the agent version, so the
    always-on knowledge tool has a live knowledge base to talk to. Safe to re-run.
"""

from __future__ import annotations

from pathlib import Path

from azure.ai.projects.models import MCPTool

from agents.shared.config import (
    ENDPOINT,
    RESOURCE_GROUP,
    SEARCH_ENDPOINT,
    SUBSCRIPTION_ID,
    get_credential,
)

# ---------------------------------------------------------------------------
# Naming — shared by the bootstrap (below) and the agent's MCP tool.
# ---------------------------------------------------------------------------
INDEX_NAME = "contoso-travel-knowledge"
KNOWLEDGE_SOURCE_NAME = "contoso-travel-knowledge-source"
KNOWLEDGE_BASE_NAME = "contoso-travel-kb"
CONNECTION_NAME = "knowledge-base-connection"
SEMANTIC_CONFIG_NAME = "default-semantic"
KB_API_VERSION = "2026-05-01-preview"

_MD_DIR = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "contoso-travel"
    / "md"
)


def knowledge_base_mcp_endpoint(search_endpoint: str) -> str:
    """MCP endpoint URL the agent's knowledge tool calls."""
    base = search_endpoint.rstrip("/")
    return f"{base}/knowledgebases/{KNOWLEDGE_BASE_NAME}/mcp?api-version={KB_API_VERSION}"


def build_knowledge_tool(search_endpoint: str) -> MCPTool:
    """Return the ``MCPTool`` that exposes the Foundry IQ knowledge base.

    The tool runs server-side in the Foundry Responses API; the model calls
    ``knowledge_base_retrieve`` which performs agentic retrieval over the
    knowledge base and returns grounded, citation-backed content.
    """
    return MCPTool(
        server_label="knowledge-base",
        server_url=knowledge_base_mcp_endpoint(search_endpoint),
        require_approval="never",
        allowed_tools=["knowledge_base_retrieve"],
        project_connection_id=CONNECTION_NAME,
    )


# ---------------------------------------------------------------------------
# Bootstrap (heavy imports are lazy so importing this module for
# ``build_knowledge_tool`` stays cheap).
# ---------------------------------------------------------------------------
def _chunk_markdown(path: Path, max_chars: int = 1800) -> list[dict]:
    """Split a Markdown file into heading-delimited chunks for indexing."""
    import re

    stem = path.stem
    title = stem.replace("-", " ").title()
    chunks: list[dict] = []
    buf: list[str] = []
    seq = 0

    def flush() -> None:
        nonlocal buf, seq
        body = "\n".join(buf).strip()
        if body:
            chunks.append(
                {"id": f"{stem}-{seq}", "title": title, "source": stem, "content": body}
            )
            seq += 1
        buf = []

    for raw in path.read_text(encoding="utf-8").splitlines():
        heading = re.match(r"^#{1,3}\s+(.*)", raw)
        if heading:
            flush()
            title = heading.group(1).strip() or title
        buf.append(raw)
        if sum(len(x) + 1 for x in buf) >= max_chars:
            flush()
    flush()
    return chunks


def _load_documents() -> list[dict]:
    docs: list[dict] = []
    for md in sorted(_MD_DIR.glob("*.md")):
        docs.extend(_chunk_markdown(md))
    return docs


def _ensure_index(credential) -> None:
    from azure.search.documents.indexes import SearchIndexClient
    from azure.search.documents.indexes.models import (
        SearchableField,
        SearchFieldDataType,
        SearchIndex,
        SemanticConfiguration,
        SemanticField,
        SemanticPrioritizedFields,
        SemanticSearch,
        SimpleField,
    )

    index = SearchIndex(
        name=INDEX_NAME,
        fields=[
            SimpleField(name="id", type=SearchFieldDataType.String, key=True),
            SearchableField(name="title", type=SearchFieldDataType.String),
            SearchableField(
                name="source", type=SearchFieldDataType.String, filterable=True
            ),
            SearchableField(name="content", type=SearchFieldDataType.String),
        ],
        semantic_search=SemanticSearch(
            configurations=[
                SemanticConfiguration(
                    name=SEMANTIC_CONFIG_NAME,
                    prioritized_fields=SemanticPrioritizedFields(
                        title_field=SemanticField(field_name="title"),
                        content_fields=[SemanticField(field_name="content")],
                        keywords_fields=[SemanticField(field_name="source")],
                    ),
                )
            ]
        ),
    )
    SearchIndexClient(endpoint=SEARCH_ENDPOINT, credential=credential).create_or_update_index(
        index
    )


def _upload_documents(credential, docs: list[dict]) -> None:
    from azure.search.documents import SearchClient

    client = SearchClient(
        endpoint=SEARCH_ENDPOINT, index_name=INDEX_NAME, credential=credential
    )
    for start in range(0, len(docs), 100):
        client.upload_documents(documents=docs[start : start + 100])


def _ensure_knowledge_source(credential) -> None:
    from azure.search.documents.indexes import SearchIndexClient
    from azure.search.documents.indexes.models import (
        SearchIndexKnowledgeSource,
        SearchIndexKnowledgeSourceParameters,
    )

    knowledge_source = SearchIndexKnowledgeSource(
        name=KNOWLEDGE_SOURCE_NAME,
        description=(
            "Contoso Travel destination guides, seasons, local tips, currency, "
            "and company/service overview."
        ),
        search_index_parameters=SearchIndexKnowledgeSourceParameters(
            search_index_name=INDEX_NAME,
            semantic_configuration_name=SEMANTIC_CONFIG_NAME,
        ),
    )
    SearchIndexClient(
        endpoint=SEARCH_ENDPOINT, credential=credential
    ).create_or_update_knowledge_source(knowledge_source)


def _ensure_knowledge_base(credential) -> None:
    from azure.search.documents.indexes import SearchIndexClient
    from azure.search.documents.indexes.models import (
        KnowledgeBase,
        KnowledgeRetrievalMinimalReasoningEffort,
        KnowledgeSourceReference,
    )

    knowledge_base = KnowledgeBase(
        name=KNOWLEDGE_BASE_NAME,
        description="Contoso Travel enterprise knowledge base (agentic retrieval).",
        knowledge_sources=[KnowledgeSourceReference(name=KNOWLEDGE_SOURCE_NAME)],
        # Extractive retrieval: return grounded passages the agent reasons over,
        # rather than a synthesized answer. No planning LLM required, so no extra
        # model/RBAC wiring. Bump to Low/Medium reasoning effort to add LLM query
        # planning once an embedding/planning model is wired up.
        retrieval_reasoning_effort=KnowledgeRetrievalMinimalReasoningEffort(),
    )
    SearchIndexClient(
        endpoint=SEARCH_ENDPOINT, credential=credential
    ).create_or_update_knowledge_base(knowledge_base)


def _project_arm_id() -> str:
    # ENDPOINT: https://{account}.services.ai.azure.com/api/projects/{project}
    host = ENDPOINT.split("://", 1)[-1]
    account = host.split(".", 1)[0]
    project = ENDPOINT.rstrip("/").rsplit("/projects/", 1)[-1]
    return (
        f"/subscriptions/{SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}"
        f"/providers/Microsoft.CognitiveServices/accounts/{account}/projects/{project}"
    )


def _ensure_project_connection(credential) -> None:
    """Create/refresh the RemoteTool connection the MCP tool authenticates through."""
    import requests

    token = credential.get_token("https://management.azure.com/.default").token
    url = (
        f"https://management.azure.com{_project_arm_id()}"
        f"/connections/{CONNECTION_NAME}?api-version=2025-10-01-preview"
    )
    body = {
        "properties": {
            "category": "RemoteTool",
            "authType": "ProjectManagedIdentity",
            "target": knowledge_base_mcp_endpoint(SEARCH_ENDPOINT),
            "isSharedToAll": True,
            "audience": "https://search.azure.com/",
            "metadata": {"ApiType": "Azure"},
        }
    }
    response = requests.put(
        url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=body,
        timeout=60,
    )
    response.raise_for_status()


def ensure_knowledge_base(*, verbose: bool = True) -> None:
    """Idempotently provision the Foundry IQ knowledge base and its connection."""
    if not SEARCH_ENDPOINT:
        raise RuntimeError(
            "AZURE_AI_SEARCH_ENDPOINT is not set. Deploy with `azd up` (enableAiSearch "
            "defaults to true) and run scripts/setup-env.ps1, or set it in .env."
        )

    credential = get_credential()
    docs = _load_documents()
    if verbose:
        print(f"Indexing {len(docs)} knowledge chunks into '{INDEX_NAME}' ...")
    _ensure_index(credential)
    _upload_documents(credential, docs)
    _ensure_knowledge_source(credential)
    _ensure_knowledge_base(credential)
    if verbose:
        print(f"Creating project connection '{CONNECTION_NAME}' ...")
    _ensure_project_connection(credential)
    if verbose:
        print(
            f"Knowledge base '{KNOWLEDGE_BASE_NAME}' ready "
            f"({len(docs)} chunks from {_MD_DIR.name}/)."
        )


def _delete_project_connection(credential) -> None:
    import requests

    token = credential.get_token("https://management.azure.com/.default").token
    url = (
        f"https://management.azure.com{_project_arm_id()}"
        f"/connections/{CONNECTION_NAME}?api-version=2025-10-01-preview"
    )
    response = requests.delete(
        url, headers={"Authorization": f"Bearer {token}"}, timeout=60
    )
    if response.status_code not in (200, 202, 204, 404):
        response.raise_for_status()


def teardown_knowledge_base(*, verbose: bool = True) -> None:
    """Delete the knowledge base, source, index, and project connection.

    Safe to call when nothing exists (each delete is best-effort). Called by
    ``cleanup.py`` so the scenario tears down everything it created.
    """
    if not SEARCH_ENDPOINT:
        return

    from azure.search.documents.indexes import SearchIndexClient

    credential = get_credential()
    client = SearchIndexClient(endpoint=SEARCH_ENDPOINT, credential=credential)
    # Delete in dependency order: base -> source -> index, then the connection.
    steps = [
        (f"knowledge base '{KNOWLEDGE_BASE_NAME}'", lambda: client.delete_knowledge_base(KNOWLEDGE_BASE_NAME)),
        (f"knowledge source '{KNOWLEDGE_SOURCE_NAME}'", lambda: client.delete_knowledge_source(KNOWLEDGE_SOURCE_NAME)),
        (f"index '{INDEX_NAME}'", lambda: client.delete_index(INDEX_NAME)),
        (f"connection '{CONNECTION_NAME}'", lambda: _delete_project_connection(credential)),
    ]
    for label, action in steps:
        try:
            action()
            if verbose:
                print(f"  Deleted {label}")
        except Exception as exc:  # noqa: BLE001
            if verbose:
                print(f"  Skip {label}: {str(exc)[:120]}")


def main() -> None:
    ensure_knowledge_base(verbose=True)


if __name__ == "__main__":
    main()
