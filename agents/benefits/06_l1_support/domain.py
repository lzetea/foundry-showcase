"""Pure fixture-backed support data, with no live Contoso Benefits connectors.

Countries are ES/BR/FR; output languages are es/pt/en. Service IDs map to ticket
categories: vpn -> network, identity -> access, collaboration -> software.
Identifiers and choices ignore surrounding whitespace and casing.

Search uses whole, accent-insensitive words/phrases and service-specific topic
groups, not generic words from remediation text. A bare service name browses
that service's runbooks. Unknown topics return an empty matches list; invalid
arguments raise ValueError. Search titles and paths identify the exact
multilingual documents returned by knowledge_documents, without a fabricated
public origin.

Ticket priorities, ordered by low/medium/high urgency, are P4/P3/P2 for a
single_user, P3/P2/P1 for multiple_users, and P2/P1/P1 for a country. Incidents do
not override that matrix. A persona's team type can raise the result by a fixed
number of levels (customer-facing teams: one level, capped at P1); the draft
reports both the base and final priority and the reason.
Drafts have no ticket ID, number or creation timestamp.
Every call reads fresh UTF-8 fixture data; no returned object is shared between
calls, and no function persists data or contacts an external system.
"""

import json
import re
import unicodedata
from collections.abc import Collection
from pathlib import Path

_FIXTURE_PATH = Path(__file__).resolve().parents[3].joinpath(
    "data", "contoso-benefits", "support.json"
)
_PRIORITY_ORDER = ("P4", "P3", "P2", "P1")


def _load_data() -> dict:
    return json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))


def _text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value.strip()


def _choice(
    value: str, name: str, choices: Collection[str], *, upper: bool = False
) -> str:
    value = _text(value, name)
    normalized = value.upper() if upper else value.casefold()
    if normalized not in choices:
        raise ValueError(
            f"Unknown {name} {value!r}. Supported values: {', '.join(sorted(choices))}."
        )
    return normalized


def _provenance(data: dict, *sources: str) -> dict:
    return {
        "synthetic": data["synthetic"],
        "as_of": data["as_of"],
        "as_of_label": data["as_of_label"],
        "source_notice": data["source_notice"],
        "sources": [data["sources"][source] for source in sources],
    }


def _employee(data: dict, persona_id: str) -> dict:
    personas = {persona["id"]: persona for persona in data["personas"]}
    persona_id = _choice(persona_id, "persona_id", personas)
    return {
        **personas[persona_id],
        "persona_id": persona_id,
        **_provenance(data, "employees"),
    }


def list_personas() -> list[dict]:
    """Return fresh, explicitly fictional employee contexts for persona selection."""
    data = _load_data()
    return [_employee(data, persona["id"]) for persona in data["personas"]]


def get_employee_context(persona_id: str) -> dict:
    """Return mocked Work IQ context, including device, team, country and language."""
    return _employee(_load_data(), persona_id)


def _tokens(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(char for char in normalized if not unicodedata.combining(char))
    return tuple(re.findall(r"[^\W_]+", unaccented))


def _term_count(query_tokens: tuple[str, ...], terms: list[str]) -> int:
    phrases = {_tokens(term) for term in terms}
    return sum(
        any(
            query_tokens[index : index + len(phrase)] == phrase
            for index in range(len(query_tokens) - len(phrase) + 1)
        )
        for phrase in phrases
        if phrase
    )


def _localized_content(data: dict, runbook: dict, language: str) -> str:
    translation = runbook["translations"][language]
    steps = "\n".join(
        f"{index}. {step}" for index, step in enumerate(translation["steps"], start=1)
    )
    return (
        f"## {data['languages'][language]}\n\n"
        f"{translation['summary']}\n\n{steps}\n\n"
        f"{translation['escalation']}\n\n{data['safety_notice'][language]}"
    )


def search_runbooks(query: str, language: str = "es") -> dict:
    """Return localized, scored matches with canonical synthetic-document citations."""
    query = _text(query, "query")
    data = _load_data()
    language = _choice(language, "language", data["languages"])
    query_tokens = _tokens(query)
    matches = []
    for runbook in data["runbooks"]:
        service = data["services"][runbook["service_id"]]
        if not _term_count(query_tokens, service["aliases"]):
            continue
        group_counts = [
            _term_count(query_tokens, terms) for terms in runbook["match_groups"]
        ]
        browsing = query_tokens in {
            _tokens(term) for term in service["browse_terms"]
        }
        if not browsing and not all(group_counts):
            continue
        score = 10 * sum(group_counts) + _term_count(
            query_tokens, runbook["context_terms"]
        )
        matches.append(
            {
                "id": runbook["id"],
                "title": runbook["title"],
                "source_path": runbook["source_path"],
                "service_id": runbook["service_id"],
                "category": service["category"],
                "language": language,
                **runbook["translations"][language],
                "content": _localized_content(data, runbook, language),
                "score": score,
                **_provenance(data, "knowledge"),
            }
        )
    matches.sort(key=lambda match: (-match["score"], match["id"]))
    return {
        "query": query,
        "language": language,
        "matches": matches,
        **_provenance(data, "knowledge"),
    }


def _service_status(data: dict, service_id: str, country: str) -> dict:
    entry = data["service_status"][country][service_id]
    incident = None
    if entry["incident_id"] is not None:
        incident = {
            **data["incidents"][entry["incident_id"]],
            **_provenance(data, "operations"),
        }
    return {
        "service_id": service_id,
        "service_name": data["services"][service_id]["name"],
        "category": data["services"][service_id]["category"],
        "country": country,
        "status": entry["status"],
        "incident": incident,
        **_provenance(data, "operations"),
    }


def get_service_status(service_id: str, country: str) -> dict:
    """Return an explicit mocked Fabric status for a supported service/country pair."""
    data = _load_data()
    service_id = _choice(service_id, "service_id", data["services"])
    country = _choice(country, "country", data["countries"], upper=True)
    return _service_status(data, service_id, country)


def _priority(data: dict, employee: dict, impact: str, urgency: str) -> tuple[str, str, str | None]:
    base = data["priority_matrix"][impact][urgency]
    rule = data.get("team_priority_uplift", {}).get(employee.get("team_type"))
    if not rule:
        return base, base, None
    raised = _PRIORITY_ORDER[min(_PRIORITY_ORDER.index(base) + rule["levels"], len(_PRIORITY_ORDER) - 1)]
    return base, raised, rule["reason"] if raised != base else None


def draft_ticket(
    persona_id: str,
    service_id: str,
    summary: str,
    impact: str = "single_user",
    urgency: str = "medium",
) -> dict:
    """Validate and describe a draft only; creation, storage and auth belong to callers."""
    data = _load_data()
    employee = _employee(data, persona_id)
    service_id = _choice(service_id, "service_id", data["services"])
    summary = _text(summary, "summary")
    impact = _choice(impact, "impact", data["priority_matrix"])
    urgency = _choice(urgency, "urgency", data["priority_matrix"][impact])
    status = _service_status(data, service_id, employee["country"])
    incident = status["incident"]
    base_priority, priority, priority_reason = _priority(data, employee, impact, urgency)
    return {
        "status": "draft",
        "persisted": False,
        "persona_id": employee["persona_id"],
        "employee_context": employee,
        "country": employee["country"],
        "language": employee["language"],
        "service_id": service_id,
        "category": status["category"],
        "summary": summary,
        "impact": impact,
        "urgency": urgency,
        "priority": priority,
        "base_priority": base_priority,
        "priority_reason": priority_reason,
        "service_status": status["status"],
        "incident": incident,
        "incident_link": incident["url"] if incident is not None else None,
        **_provenance(data, "employees", "operations"),
    }


def knowledge_documents() -> list[dict]:
    """Return the multilingual synthetic Confluence documents for endpoint publication."""
    data = _load_data()
    documents = []
    for runbook in data["runbooks"]:
        content = (
            f"# {runbook['title']}\n\n"
            f"{data['source_notice']}\n\n"
            f"{data['as_of_label']} ({data['as_of']})\n\n"
            + "\n\n".join(
                _localized_content(data, runbook, language)
                for language in data["languages"]
            )
        )
        documents.append(
            {
                "id": runbook["id"],
                "title": runbook["title"],
                "content": content,
                "source_path": runbook["source_path"],
                "service_id": runbook["service_id"],
                "languages": list(data["languages"]),
                **_provenance(data, "knowledge"),
            }
        )
    return documents
