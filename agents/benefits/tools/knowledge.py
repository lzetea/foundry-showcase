"""Index synthetic documents into two isolated, real Foundry IQ knowledge bases."""

from __future__ import annotations

import base64
import importlib

from agents.benefits.common import SPECS, remote_base_url

KB_API_VERSION = "2026-05-01-preview"


def names(scenario: str) -> dict[str, str]:
    prefix = SPECS[scenario].name
    return {
        "index": f"{prefix}-knowledge",
        "source": f"{prefix}-source",
        "base": f"{prefix}-kb",
        "connection": f"{prefix}-knowledge",
    }


def mcp_endpoint(scenario: str, search_endpoint: str) -> str:
    return (
        f"{search_endpoint.rstrip('/')}/knowledgebases/{names(scenario)['base']}"
        f"/mcp?api-version={KB_API_VERSION}"
    )


def build_knowledge_tool(scenario: str, search_endpoint: str):
    from azure.ai.projects.models import MCPTool

    return MCPTool(
        server_label="contoso-knowledge",
        server_url=mcp_endpoint(scenario, search_endpoint),
        require_approval="never",
        allowed_tools=["knowledge_base_retrieve"],
        project_connection_id=names(scenario)["connection"],
    )


def index_documents(scenario: str, base_url: str) -> list[dict[str, str]]:
    base_url = remote_base_url(base_url)
    domain = importlib.import_module(f"agents.benefits.{scenario}.domain")
    return [
        {
            "id": base64.urlsafe_b64encode(document["source_path"].encode()).decode(),
            "title": document["title"],
            "content": "SYNTHETIC DEMO DOCUMENT - NOT CONTOSO BENEFITS POLICY\n\n" + document["content"],
            "url": base_url + document["source_path"],
        }
        for document in domain.knowledge_documents()
    ]


def ensure_knowledge_base(scenario: str, search_endpoint: str, base_url: str, credential) -> None:
    from azure.search.documents import SearchClient
    from azure.search.documents.indexes import SearchIndexClient
    from azure.search.documents.indexes.models import (
        KnowledgeBase,
        KnowledgeRetrievalMinimalReasoningEffort,
        KnowledgeSourceReference,
        SearchableField,
        SearchFieldDataType,
        SearchIndex,
        SearchIndexFieldReference,
        SearchIndexKnowledgeSource,
        SearchIndexKnowledgeSourceParameters,
        SemanticConfiguration,
        SemanticField,
        SemanticPrioritizedFields,
        SemanticSearch,
        SimpleField,
    )

    if not search_endpoint:
        raise ValueError("AZURE_AI_SEARCH_ENDPOINT is required for Foundry IQ setup.")
    identifiers = names(scenario)
    documents = index_documents(scenario, base_url)
    if not documents:
        raise ValueError(f"No synthetic knowledge documents found for {scenario}.")
    with SearchIndexClient(endpoint=search_endpoint, credential=credential) as indexes:
        indexes.create_or_update_index(
            SearchIndex(
                name=identifiers["index"],
                fields=[
                    SimpleField(name="id", type=SearchFieldDataType.String, key=True),
                    SearchableField(name="title", type=SearchFieldDataType.String),
                    SearchableField(name="content", type=SearchFieldDataType.String),
                    SimpleField(name="url", type=SearchFieldDataType.String),
                ],
                semantic_search=SemanticSearch(
                    configurations=[
                        SemanticConfiguration(
                            name="default-semantic",
                            prioritized_fields=SemanticPrioritizedFields(
                                title_field=SemanticField(field_name="title"),
                                content_fields=[SemanticField(field_name="content")],
                            ),
                        )
                    ]
                ),
            )
        )
        with SearchClient(
            endpoint=search_endpoint, index_name=identifiers["index"], credential=credential
        ) as client:
            results = client.upload_documents(documents=documents)
            failed = [result.key for result in results if not result.succeeded]
            if failed:
                raise RuntimeError(f"Search rejected synthetic documents: {', '.join(failed)}")
        indexes.create_or_update_knowledge_source(
            SearchIndexKnowledgeSource(
                name=identifiers["source"],
                description="Synthetic Contoso Benefits demo documents; not official policy.",
                search_index_parameters=SearchIndexKnowledgeSourceParameters(
                    search_index_name=identifiers["index"],
                    semantic_configuration_name="default-semantic",
                    source_data_fields=[
                        SearchIndexFieldReference(name="title"),
                        SearchIndexFieldReference(name="content"),
                        SearchIndexFieldReference(name="url"),
                    ],
                ),
            )
        )
        indexes.create_or_update_knowledge_base(
            KnowledgeBase(
                name=identifiers["base"],
                description="Synthetic demo corpus; real Foundry IQ retrieval.",
                knowledge_sources=[KnowledgeSourceReference(name=identifiers["source"])],
                retrieval_reasoning_effort=KnowledgeRetrievalMinimalReasoningEffort(),
            )
        )
