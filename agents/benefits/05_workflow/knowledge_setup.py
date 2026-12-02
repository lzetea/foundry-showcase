"""
Foundry IQ knowledge base for the Contoso Benefits regulatory desk (scenario 05).

Scenario 05 deliberately splits its grounding by data shape:

* **Narrative** (scheme obligations, precedent memos, playbooks, legal opinions)
  lives here, in a Foundry IQ knowledge base, and is retrieved with citations.
* **Figures** (benefit volume, float balance, merchant counts) stay in
  ``exposure.csv`` behind a deterministic lookup, because the assessor scores on
  them and a retrieved number is not good enough for that.

``ensure_knowledge_base()`` is the idempotent bootstrap; run it once after the
documents change. ``knowledge_base_mcp_endpoint()`` is what the hosted analyst
agents call at run time.

Adapted from ``agents/travel/01_prompt_agent/knowledge_setup.py``, which is already
proven against this Foundry project.
"""

from __future__ import annotations

from pathlib import Path

from agents.shared.config import (
    ENDPOINT,
    RESOURCE_GROUP,
    SEARCH_ENDPOINT,
    SUBSCRIPTION_ID,
    get_credential,
)

INDEX_NAME = "contoso-desk-knowledge"
KNOWLEDGE_SOURCE_NAME = "contoso-desk-knowledge-source"
KNOWLEDGE_BASE_NAME = "contoso-desk-kb"
CONNECTION_NAME = "benefits-knowledge-connection"
SEMANTIC_CONFIG_NAME = "default-semantic"
KB_API_VERSION = "2026-05-01-preview"

_MD_DIR = Path(__file__).resolve().parents[3] / "data" / "contoso-benefits" / "md"


def knowledge_base_mcp_endpoint(search_endpoint: str) -> str:
    """MCP endpoint the analyst agents call for ``knowledge_base_retrieve``."""
    base = search_endpoint.rstrip("/")
    return f"{base}/knowledgebases/{KNOWLEDGE_BASE_NAME}/mcp?api-version={KB_API_VERSION}"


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
            SearchableField(name="source", type=SearchFieldDataType.String, filterable=True),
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
    SearchIndexClient(endpoint=SEARCH_ENDPOINT, credential=credential).create_or_update_index(index)


def _upload_documents(credential, docs: list[dict]) -> None:
    from azure.search.documents import SearchClient

    client = SearchClient(endpoint=SEARCH_ENDPOINT, index_name=INDEX_NAME, credential=credential)
    for start in range(0, len(docs), 100):
        client.upload_documents(documents=docs[start : start + 100])


def _delete_stale_documents(credential, docs: list[dict]) -> list[str]:
    """Remove chunks whose source document no longer exists (uploads only upsert)."""
    from azure.search.documents import SearchClient

    client = SearchClient(endpoint=SEARCH_ENDPOINT, index_name=INDEX_NAME, credential=credential)
    current = {doc["id"] for doc in docs}
    stale = [hit["id"] for hit in client.search(search_text="*", select=["id"], top=1000) if hit["id"] not in current]
    if stale:
        client.delete_documents(documents=[{"id": doc_id} for doc_id in stale])
    return stale


def _ensure_knowledge_source(credential) -> None:
    from azure.search.documents.indexes import SearchIndexClient
    from azure.search.documents.indexes.models import (
        SearchIndexKnowledgeSource,
        SearchIndexKnowledgeSourceParameters,
    )

    knowledge_source = SearchIndexKnowledgeSource(
        name=KNOWLEDGE_SOURCE_NAME,
        description=(
            "Contoso Benefits market scheme dossiers, precedent memos, the "
            "prefunding/float playbook, and standing legal opinions (synthetic demo corpus)."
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
        description="Contoso Benefits regulatory knowledge base (synthetic demo corpus, agentic retrieval).",
        knowledge_sources=[KnowledgeSourceReference(name=KNOWLEDGE_SOURCE_NAME)],
        # Extractive: return grounded passages, no planning LLM (no embedding
        # model is deployed in this sandbox).
        retrieval_reasoning_effort=KnowledgeRetrievalMinimalReasoningEffort(),
    )
    SearchIndexClient(
        endpoint=SEARCH_ENDPOINT, credential=credential
    ).create_or_update_knowledge_base(knowledge_base)


def _project_arm_id() -> str:
    host = ENDPOINT.split("://", 1)[-1]
    account = host.split(".", 1)[0]
    project = ENDPOINT.rstrip("/").rsplit("/projects/", 1)[-1]
    return (
        f"/subscriptions/{SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}"
        f"/providers/Microsoft.CognitiveServices/accounts/{account}/projects/{project}"
    )


def _ensure_project_connection(credential) -> None:
    """RemoteTool connection the knowledge tool authenticates through."""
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
    """Idempotently provision the knowledge base and its project connection."""
    if not SEARCH_ENDPOINT:
        raise RuntimeError(
            "AZURE_AI_SEARCH_ENDPOINT is not set. Deploy with `azd up` and run "
            "scripts/setup-env.ps1, or set it in .env."
        )

    credential = get_credential()
    docs = _load_documents()
    if verbose:
        n_files = len({d["source"] for d in docs})
        print(f"Indexing {len(docs)} chunks from {n_files} documents into '{INDEX_NAME}' ...")
    _ensure_index(credential)
    _upload_documents(credential, docs)
    stale = _delete_stale_documents(credential, docs)
    if verbose and stale:
        print(f"Removed {len(stale)} stale chunks: {', '.join(sorted(stale))}")
    _ensure_knowledge_source(credential)
    _ensure_knowledge_base(credential)
    if verbose:
        print(f"Creating project connection '{CONNECTION_NAME}' ...")
    _ensure_project_connection(credential)
    if verbose:
        print(f"Knowledge base '{KNOWLEDGE_BASE_NAME}' ready.")


if __name__ == "__main__":
    ensure_knowledge_base()
