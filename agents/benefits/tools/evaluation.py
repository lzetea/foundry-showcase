"""Scenario-specific eval evidence, derived from the same synthetic fixtures as the tools."""

from __future__ import annotations

import importlib
import json

from agents.benefits.common import REVIEW, SUPPORT


def evaluation_rows(scenario: str) -> list[dict[str, str]]:
    domain = importlib.import_module(f"agents.benefits.{scenario}.domain")
    if scenario == SUPPORT.scenario:
        evidence = [
            {
                "persona": domain.get_employee_context("es-employee"),
                "service_status": domain.get_service_status("vpn", "ES"),
                "runbooks": domain.search_runbooks(SUPPORT.queries[0], "es"),
            },
            {
                "persona": domain.get_employee_context("br-employee"),
                "service_status": domain.get_service_status("vpn", "BR"),
                "runbooks": domain.search_runbooks("Update the outdated VPN client", "en"),
            },
            domain.get_service_status("vpn", "ES"),
        ]
        queries = SUPPORT.queries
    elif scenario == REVIEW.scenario:
        evidence = [
            domain.get_service_kpis("ES", "2026-09"),
            domain.build_review_pack("ES", "2026-09"),
            domain.get_delivery_targets("BR"),
        ]
        queries = REVIEW.queries
    else:
        raise ValueError(f"No Contoso Benefits evaluation dataset for {scenario!r}.")
    return [
        {
            "query": query,
            "context": json.dumps(context, ensure_ascii=False),
            "ground_truth": (
                "Use only the supplied synthetic evidence, preserving exact values, units and source citations. "
                "Disclose mock data. Do not claim real tickets, real distribution, caller identity, "
                "a live Fabric/Work IQ query, or an unmeasured time saving."
            ),
        }
        for query, context in zip(queries, evidence, strict=True)
    ]
