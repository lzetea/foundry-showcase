"""Isolated tests for the synthetic domain; no existing agents or connectors imported."""

import copy
import importlib.util
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_DOMAIN_PATH = _ROOT.joinpath("agents", "benefits", "06_l1_support", "domain.py")
_DATA_PATH = _ROOT.joinpath("data", "contoso-benefits", "support.json")
_AS_OF = "2026-09-22T12:00:00Z"
_CATEGORIES = {"vpn": "network", "identity": "access", "collaboration": "software"}
_PRIORITIES = [
    ("single_user", "low", "P4"),
    ("single_user", "medium", "P3"),
    ("single_user", "high", "P2"),
    ("multiple_users", "low", "P3"),
    ("multiple_users", "medium", "P2"),
    ("multiple_users", "high", "P1"),
    ("country", "low", "P2"),
    ("country", "medium", "P1"),
    ("country", "high", "P1"),
]
_DEMO_PROMPTS = [
    ("es", "Mi VPN se corta cada mañana, ¿qué hago?"),
    ("pt", "Minha VPN cai todas as manhãs, o que faço?"),
    ("en", "My VPN drops every morning, what should I do?"),
]
_LANGUAGE_MARKERS = {
    "es": ("mañana", "Guarda el trabajo"),
    "pt": ("manhã", "Salve o trabalho"),
    "en": ("morning", "Save your work"),
}


def _expected_priority(persona_id, matrix_priority):
    order = ["P4", "P3", "P2", "P1"]
    if persona_id != "br-employee":
        return matrix_priority
    return order[min(order.index(matrix_priority) + 1, len(order) - 1)]


@pytest.fixture(scope="module")
def domain():
    spec = importlib.util.spec_from_file_location("contoso_support_domain", _DOMAIN_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assert_synthetic(record):
    assert record["synthetic"] is True
    assert record["as_of"] == _AS_OF
    assert "fictional" in record["as_of_label"]
    assert "not real Contoso Benefits records" in record["source_notice"]
    assert record["sources"]
    assert all(source["mocked"] is True for source in record["sources"])


def test_personas_and_utf8_context(domain):
    personas = domain.list_personas()
    assert [persona["id"] for persona in personas] == ["es-employee", "br-employee"]
    for persona, country, language in zip(personas, ("ES", "BR"), ("es", "pt")):
        assert persona == domain.get_employee_context(persona["id"])
        assert persona["fictional"] is True
        assert persona["country"] == country
        assert persona["language"] == language
        assert persona["team"]
        assert persona["device"]["managed"] is True
        assert persona["device"]["os"]
        assert persona["email"].endswith("@contoso.example")
        assert persona["sources"][0]["system"] == "Work IQ"
        assert_synthetic(persona)
    assert "Lucia" in personas[0]["name"]
    assert "Joao" in personas[1]["name"]
    assert "beneficios" in personas[1]["team"]
    assert not any(char in personas[0]["name"] + personas[1]["name"] for char in "íãóáéç")


def test_personas_differ_by_device_compliance_and_team(domain):
    lucia = domain.get_employee_context("es-employee")
    joao = domain.get_employee_context("br-employee")
    assert lucia["team_type"] == "back_office"
    assert lucia["device"]["compliance_status"] == "compliant"
    assert lucia["device"]["vpn_client"]["status"] == "up_to_date"
    assert lucia["device"]["compliance_findings"] == []
    assert joao["team_type"] == "customer_facing"
    assert "MacBook" in joao["device"]["model"]
    assert joao["device"]["compliance_status"] == "non_compliant"
    assert joao["device"]["vpn_client"] == {"version": "5.2.1", "required_version": "6.1.0", "status": "outdated"}
    assert "5.2.1" in joao["device"]["compliance_findings"][0]


@pytest.mark.parametrize("language,query", _DEMO_PROMPTS)
def test_demo_prompts_have_exact_citable_remediation(domain, language, query):
    result = domain.search_runbooks(query, language)
    assert result["query"] == query
    assert result["language"] == language
    assert_synthetic(result)
    assert [match["id"] for match in result["matches"]] == ["vpn-morning"]
    match = result["matches"][0]
    assert match["source_path"] == "/knowledge/support/vpn-morning"
    assert match["service_id"] == "vpn"
    assert match["language"] == language
    assert len(match["steps"]) >= 3
    assert "MFA" in match["content"]
    assert_synthetic(match)
    document = next(doc for doc in domain.knowledge_documents() if doc["id"] == match["id"])
    assert match["title"] == document["title"]
    assert match["source_path"] == document["source_path"]
    assert match["content"] in document["content"]
    assert all(step in document["content"] for step in match["steps"])
    summary_marker, content_marker = _LANGUAGE_MARKERS[language]
    assert summary_marker in match["summary"]
    assert content_marker in match["content"]


@pytest.mark.parametrize("language,query", _DEMO_PROMPTS)
def test_search_ignores_accents_case_and_unicode_normalization(domain, language, query):
    original = domain.search_runbooks(query, language)["matches"]
    unaccented = "".join(
        char
        for char in unicodedata.normalize("NFKD", query)
        if not unicodedata.combining(char)
    )
    for variant in (unaccented, query.upper(), unicodedata.normalize("NFD", query)):
        assert domain.search_runbooks(variant, language)["matches"] == original


@pytest.mark.parametrize(
    "query,language,expected",
    [
        ("La VPN no conecta", "es", "vpn-connectivity"),
        ("VPN não conecta", "pt", "vpn-connectivity"),
        ("La red privada virtual está lenta", "es", "vpn-performance"),
        ("A rede privada virtual apresenta lentidão", "pt", "vpn-performance"),
        ("No recibo el código MFA", "es", "identity-mfa"),
        ("Não recebo o código no autenticador", "pt", "identity-mfa"),
        ("Mi cuenta corporativa está bloqueada", "es", "identity-locked"),
        ("Minha conta corporativa está bloqueada", "pt", "identity-locked"),
        ("Olvidé mi contraseña", "es", "identity-password"),
        ("Esqueci minha senha", "pt", "identity-password"),
        ("Teams: el micrófono no funciona", "es", "collaboration-audio"),
        ("Teams está sem áudio", "pt", "collaboration-audio"),
        ("No llegan los mensajes de Teams", "es", "collaboration-messages"),
        ("As notificações do Teams estão atrasadas", "pt", "collaboration-messages"),
        ("My VPN drops every morning", "es", "vpn-morning"),
        ("Minha VPN cai todas as manhãs", "es", "vpn-morning"),
        ("My VPN client is outdated, how do I update it?", "en", "vpn-client-update"),
        ("Mi cliente VPN está desactualizado", "es", "vpn-client-update"),
        ("O cliente da VPN está desatualizado", "pt", "vpn-client-update"),
        ("The VPN cannot connect", "en", "vpn-connectivity"),
    ],
)
def test_search_is_topic_scoped_and_all_citations_resolve(domain, query, language, expected):
    matches = domain.search_runbooks(query, language)["matches"]
    assert [match["id"] for match in matches] == [expected]
    documents = {doc["source_path"]: doc for doc in domain.knowledge_documents()}
    for match in matches:
        document = documents[match["source_path"]]
        assert match["id"] == document["id"]
        assert match["title"] == document["title"]
        assert match["content"] in document["content"]


@pytest.mark.parametrize(
    "query",
    [
        "¿Cuál es la receta de tortilla?",
        "Como preparo café amanhã?",
        "mañana manhã morning",
        "¿Qué hago?",
        "La VPN tiene un problema de cámara",
        "Teams está lento",
        "Mañana instalaré VPN",
        "Mi cuenta bancaria está bloqueada",
        "notvpn cai todas as manhãs",
        "steamship audio",
        "???",
    ],
)
def test_unrelated_queries_do_not_return_irrelevant_documents(domain, query):
    result = domain.search_runbooks(query)
    assert result["matches"] == []
    assert_synthetic(result)


@pytest.mark.parametrize("query,service", [("VPN", "vpn"), ("identity", "identity"), ("Teams", "collaboration")])
def test_bare_service_browse_is_scoped_and_stably_sorted(domain, query, service):
    result = domain.search_runbooks(query)
    matches = result["matches"]
    assert matches
    assert all(match["service_id"] == service for match in matches)
    assert matches == sorted(matches, key=lambda match: (-match["score"], match["id"]))
    assert result == domain.search_runbooks(query)


@pytest.mark.parametrize("language", ["es", "pt", "en"])
def test_all_search_sources_resolve_to_single_segment_document_routes(domain, language):
    documents = domain.knowledge_documents()
    documents_by_path = {document["source_path"]: document for document in documents}
    assert len(documents_by_path) == len(documents)
    matches = [
        match
        for service_id in _CATEGORIES
        for match in domain.search_runbooks(service_id, language)["matches"]
    ]
    assert len(matches) == len(documents)
    assert {match["source_path"] for match in matches} == set(documents_by_path)
    for match in matches:
        route = re.fullmatch(r"/knowledge/([^/?#]+)/([^/?#]+)", match["source_path"])
        assert route is not None
        assert route.groups() == ("support", match["id"])
        document = documents_by_path[match["source_path"]]
        assert document["id"] == match["id"]
        assert document["title"] == match["title"]
        assert match["content"] in document["content"]


def test_knowledge_documents_are_multilingual_and_transparent(domain):
    documents = domain.knowledge_documents()
    assert len(documents) == 9
    assert len({document["id"] for document in documents}) == 9
    assert len({document["source_path"] for document in documents}) == 9
    for document in documents:
        assert {"id", "title", "content", "source_path"} <= document.keys()
        assert document["source_path"] == f"/knowledge/support/{document['id']}"
        assert document["languages"] == ["es", "pt", "en"]
        assert document["sources"][0]["system"] == "Confluence"
        assert "## Español" in document["content"]
        assert "## Português" in document["content"]
        assert "## English" in document["content"]
        assert "mantén activos el firewall" in document["content"]
        assert "mantenha ativos o firewall" in document["content"]
        assert "keep the firewall, antivirus" in document["content"]
        assert "Nunca compartas contraseñas" in document["content"]
        assert "Nunca compartilhe senhas" in document["content"]
        assert "Never share passwords" in document["content"]
        assert "not real Contoso Benefits records" in document["content"]
        assert_synthetic(document)


@pytest.mark.parametrize("country", ["ES", "BR", "FR"])
@pytest.mark.parametrize("service_id,category", list(_CATEGORIES.items()))
def test_all_supported_country_service_pairs_have_explicit_statuses(domain, country, service_id, category):
    known = {
        ("ES", "vpn"): "mock-es-vpn-morning",
        ("FR", "collaboration"): "mock-fr-collaboration-messages",
    }
    result = domain.get_service_status(service_id, country)
    assert result["service_id"] == service_id
    assert result["country"] == country
    assert result["category"] == category
    assert result["sources"][0]["system"] == "Fabric"
    assert_synthetic(result)
    expected = known.get((country, service_id))
    if expected is None:
        assert result["status"] == "operational"
        assert result["incident"] is None
    else:
        assert result["status"] == "degraded"
        incident = result["incident"]
        assert incident["id"] == expected
        assert incident["service_id"] == service_id
        assert incident["country"] == country
        assert incident["url"] == f"https://status.contoso.example/incidents/{expected}"
        assert incident["source_path"] in {
            document["source_path"] for document in domain.knowledge_documents()
        }
        assert_synthetic(incident)


def test_service_country_and_choice_normalization(domain):
    assert domain.get_service_status(" VPN ", " es ") == domain.get_service_status("vpn", "ES")
    assert domain.get_service_status("COLLABORATION", "fr") == domain.get_service_status("collaboration", "FR")
    assert domain.get_employee_context(" ES-EMPLOYEE ") == domain.get_employee_context("es-employee")
    assert domain.search_runbooks("  VPN  ", " PT ") == domain.search_runbooks("VPN", "pt")
    assert domain.draft_ticket(
        " BR-EMPLOYEE ", " IDENTITY ", "  Esqueci minha senha  ", " MULTIPLE_USERS ", " HIGH "
    ) == domain.draft_ticket(
        "br-employee", "identity", "Esqueci minha senha", "multiple_users", "high"
    )


@pytest.mark.parametrize("persona_id", ["es-employee", "br-employee"])
@pytest.mark.parametrize("service_id,category", list(_CATEGORIES.items()))
@pytest.mark.parametrize("impact,urgency,priority", _PRIORITIES)
def test_draft_priority_category_and_incident_are_deterministic(
    domain, persona_id, service_id, category, impact, urgency, priority
):
    arguments = (persona_id, service_id, "Problema fictício de acesso", impact, urgency)
    draft = domain.draft_ticket(*arguments)
    assert draft == domain.draft_ticket(*arguments)
    assert draft["status"] == "draft"
    assert draft["persisted"] is False
    assert draft["priority"] == _expected_priority(persona_id, priority)
    assert draft["base_priority"] == priority
    assert draft["category"] == category
    assert draft["service_id"] == service_id
    assert draft["impact"] == impact
    assert draft["urgency"] == urgency
    assert draft["summary"] == arguments[2]
    assert draft["employee_context"] == domain.get_employee_context(persona_id)
    assert draft["country"] == draft["employee_context"]["country"]
    assert draft["language"] == draft["employee_context"]["language"]
    assert {"id", "ticket_id", "ticket_number", "number", "created_at"}.isdisjoint(draft)
    assert_synthetic(draft)
    status = domain.get_service_status(service_id, draft["country"])
    assert draft["service_status"] == status["status"]
    assert draft["incident"] == status["incident"]
    if status["incident"] is not None:
        assert draft["incident_link"] == status["incident"]["url"]
    else:
        assert draft["incident_link"] is None


def test_same_problem_differs_by_country_incident_and_team_priority(domain):
    lucia = domain.draft_ticket("es-employee", "vpn", "La VPN se corta cada mañana")
    joao = domain.draft_ticket("br-employee", "vpn", "My VPN drops every morning")
    assert (lucia["base_priority"], lucia["priority"], lucia["priority_reason"]) == ("P3", "P3", None)
    assert lucia["incident"]["id"] == "mock-es-vpn-morning"
    assert (joao["base_priority"], joao["priority"]) == ("P3", "P2")
    assert "Customer-facing" in joao["priority_reason"]
    assert joao["incident"] is None and joao["incident_link"] is None
    assert joao["service_status"] == "operational"
    capped = domain.draft_ticket("br-employee", "vpn", "Outage", "country", "high")
    assert (capped["base_priority"], capped["priority"], capped["priority_reason"]) == ("P1", "P1", None)


def test_default_ticket_options(domain):
    draft = domain.draft_ticket("es-employee", "vpn", "  Mi VPN se corta cada mañana  ")
    assert (draft["impact"], draft["urgency"], draft["priority"]) == ("single_user", "medium", "P3")
    assert draft["category"] == "network"
    assert draft["summary"] == "Mi VPN se corta cada mañana"


@pytest.mark.parametrize("invalid", ["", " \n\t ", None, 42, False, [], {}])
@pytest.mark.parametrize(
    "method,args,position,field",
    [
        ("get_employee_context", ("es-employee",), 0, "persona_id"),
        ("search_runbooks", ("VPN", "es"), 0, "query"),
        ("search_runbooks", ("VPN", "es"), 1, "language"),
        ("get_service_status", ("vpn", "ES"), 0, "service_id"),
        ("get_service_status", ("vpn", "ES"), 1, "country"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "single_user", "medium"), 0, "persona_id"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "single_user", "medium"), 1, "service_id"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "single_user", "medium"), 2, "summary"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "single_user", "medium"), 3, "impact"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "single_user", "medium"), 4, "urgency"),
    ],
)
def test_empty_and_wrong_type_inputs_raise_informative_value_errors(
    domain, invalid, method, args, position, field
):
    arguments = list(args)
    arguments[position] = invalid
    with pytest.raises(ValueError, match=rf"{field} must be a non-empty string"):
        getattr(domain, method)(*arguments)


@pytest.mark.parametrize(
    "method,args,field,supported",
    [
        ("get_employee_context", ("real-employee",), "persona_id", "es-employee"),
        ("search_runbooks", ("VPN", "de"), "language", "en"),
        ("search_runbooks", ("VPN", "fr"), "language", "es"),
        ("search_runbooks", ("VPN", "pt-BR"), "language", "pt"),
        ("get_service_status", ("teams", "ES"), "service_id", "collaboration"),
        ("get_service_status", ("mail", "ES"), "service_id", "vpn"),
        ("get_service_status", ("vpn", "US"), "country", "FR"),
        ("get_service_status", ("vpn", "España"), "country", "ES"),
        ("draft_ticket", ("unknown", "vpn", "Test"), "persona_id", "br-employee"),
        ("draft_ticket", ("es-employee", "mail", "Test"), "service_id", "identity"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "global"), "impact", "country"),
        ("draft_ticket", ("es-employee", "vpn", "Test", "single_user", "critical"), "urgency", "high"),
    ],
)
def test_unknown_values_are_not_silently_defaulted(domain, method, args, field, supported):
    with pytest.raises(ValueError, match=rf"Unknown {field}.*Supported values:.*{supported}"):
        getattr(domain, method)(*args)


def test_fixture_is_repo_relative_not_working_directory(domain, monkeypatch):
    expected = domain.knowledge_documents()
    monkeypatch.chdir(_DOMAIN_PATH.parent)
    assert domain.knowledge_documents() == expected
    assert domain.get_employee_context("es-employee")["email"].endswith(".example")


def test_returned_objects_cannot_mutate_later_calls_or_fixture(domain):
    fixture_before = _DATA_PATH.read_bytes()
    calls = [
        lambda: domain.list_personas(),
        lambda: domain.get_employee_context("es-employee"),
        lambda: domain.search_runbooks(_DEMO_PROMPTS[0][1]),
        lambda: domain.get_service_status("vpn", "ES"),
        lambda: domain.draft_ticket("es-employee", "vpn", "Cortes cada mañana"),
        lambda: domain.knowledge_documents(),
    ]

    def corrupt(value):
        if isinstance(value, dict):
            for child in list(value.values()):
                corrupt(child)
            value["mutated_by_caller"] = True
        elif isinstance(value, list):
            for child in value:
                corrupt(child)
            value.clear()

    for call in calls:
        result = call()
        expected = copy.deepcopy(result)
        corrupt(result)
        assert call() == expected
    assert _DATA_PATH.read_bytes() == fixture_before


def test_fixtures_and_outputs_have_only_reserved_domains_and_json_values(domain):
    fixture = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    assert set(fixture["services"]) == set(_CATEGORIES)
    assert {service["category"] for service in fixture["services"].values()} == set(_CATEGORIES.values())
    assert set(fixture["countries"]) == {"ES", "BR", "FR"}
    payload = [
        fixture,
        domain.list_personas(),
        domain.get_employee_context("br-employee"),
        domain.search_runbooks(_DEMO_PROMPTS[1][1], "pt"),
        domain.get_service_status("collaboration", "FR"),
        domain.draft_ticket("es-employee", "vpn", _DEMO_PROMPTS[0][1]),
        domain.knowledge_documents(),
    ]
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    assert json.loads(encoded) == payload
    assert "Lucia" in encoded and "Joao" in encoded
    urls = re.findall(r"https?://[^\"\s]+", encoded)
    emails = re.findall(r"[\w.+-]+@([\w.-]+)", encoded)
    assert urls and emails
    for url in urls:
        hostname = urlsplit(url).hostname
        assert hostname is not None and hostname.endswith(".example")
    assert all(hostname.endswith(".example") for hostname in emails)


def _all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _all_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _all_strings(item)


def test_fixture_text_has_no_encoding_damage(domain):
    fixture = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    damaged = [text for text in _all_strings(fixture) if re.search(r"\?(?=\w)|\s\?\s", text)]
    assert damaged == []
    titles = {document["id"]: document["title"] for document in domain.knowledge_documents()}
    assert "mañana" in titles["vpn-morning"] and "manhãs" in titles["vpn-morning"]
    assert "notificações" in titles["collaboration-messages"]
    update = domain.search_runbooks("Mi cliente VPN está desactualizado", "es")["matches"][0]
    assert "Guía ficticia" in update["summary"]
    assert "—" in domain.get_employee_context("br-employee")["team"]
