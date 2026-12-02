"""Synthetic, stateless business data for the Contoso Benefits L1 support demo."""

from .domain import (
    draft_ticket,
    get_employee_context,
    get_service_status,
    knowledge_documents,
    list_personas,
    search_runbooks,
)

__all__ = [
    "draft_ticket",
    "get_employee_context",
    "get_service_status",
    "knowledge_documents",
    "list_personas",
    "search_runbooks",
]
