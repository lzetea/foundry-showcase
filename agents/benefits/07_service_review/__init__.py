"""Synthetic, read-only business facts for the monthly service-review demo."""

from .domain import (
    build_review_pack,
    get_delivery_targets,
    get_service_kpis,
    knowledge_documents,
)

__all__ = [
    "get_service_kpis",
    "build_review_pack",
    "get_delivery_targets",
    "knowledge_documents",
]
