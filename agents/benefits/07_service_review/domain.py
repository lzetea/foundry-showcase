"""Deterministic synthetic facts; no model, network, sends or state writes.

Thresholds and weights are Decimal inputs. Exact rational arithmetic keeps SLA
decisions and comparison directions independent of display rounding. Public
numeric values are presentation-rounded; ``exact_value`` retains their ratio.
Only the bundled, validated JSON fixture is read. Returned objects are fresh.
"""

import json
import re
import unicodedata
from copy import deepcopy
from datetime import date
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from fractions import Fraction
from math import isfinite
from pathlib import Path
from string import Formatter

__all__ = [
    "get_service_kpis",
    "build_review_pack",
    "get_delivery_targets",
    "knowledge_documents",
]

_FIXTURE_PATH = (
    Path(__file__).resolve().parents[3] / "data" / "contoso-benefits" / "service_review.json"
)
_CLASSIFICATION = "SYNTHETIC DEMO DATA - NOT PRODUCTION"
_SPECS = {
    "weighted_sla_pct": ("%", ">=", 2),
    "availability_pct": ("%", ">=", 2),
    "mean_resolution_minutes": ("minutes", "<=", 2),
    "mean_first_response_minutes": ("minutes", "<=", 2),
    "backlog": ("incidents", "<=", 0),
}
_COUNTERS = (
    "opening_backlog",
    "incidents_opened",
    "incidents_resolved",
    "resolution_minutes_total",
    "first_response_count",
    "first_response_minutes_total",
    "total_service_minutes",
    "downtime_minutes",
)
_DOCUMENTS = (
    "dataset",
    "kpi_glossary",
    "sla_rules",
    "report_template",
    "delivery_targets",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"Synthetic service review: {message}")


def _object(value: object, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"Synthetic service review: {label} must be an object")
    return value


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Synthetic service review: {label} must be a nonempty string")
    return value


def _list(value: object, label: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"Synthetic service review: {label} must be a list")
    return value


def _count(value: object, label: str, positive: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Synthetic service review: {label} must be an integer")
    _require(value > 0 if positive else value >= 0, f"{label} is out of range")
    return value


def _decimal(value: object, label: str, positive: bool = False) -> Decimal:
    text = _text(value, label)
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Synthetic service review: invalid decimal for {label}") from exc
    _require(number.is_finite(), f"{label} must be finite")
    _require(number > 0 if positive else number >= 0, f"{label} is out of range")
    return number


def _month(value: object) -> str:
    text = _text(value, "month")
    _require(
        re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", text) is not None,
        "month must use YYYY-MM",
    )
    try:
        date.fromisoformat(f"{text}-01")
    except ValueError as exc:
        raise ValueError("Synthetic service review: month must be a valid YYYY-MM") from exc
    return text


def _previous_month(month: str) -> str:
    year, number = map(int, month.split("-"))
    return f"{year - 1:04d}-12" if number == 1 else f"{year:04d}-{number - 1:02d}"


def _country_key(value: object) -> str:
    text = unicodedata.normalize("NFKD", _text(value, "country").casefold())
    return " ".join(
        "".join(char for char in text if not unicodedata.combining(char)).split()
    )


def _validate_format(value: object, fields: set[str], label: str) -> None:
    text = _text(value, label)
    try:
        parts = list(Formatter().parse(text))
    except ValueError as exc:
        raise ValueError(f"Synthetic service review: invalid {label}") from exc
    actual = {field for _, field, _, _ in parts if field is not None}
    _require(actual == fields, f"{label} must contain exactly {sorted(fields)}")
    _require(
        all(not spec and conversion is None for _, _, spec, conversion in parts),
        f"{label} must use plain placeholders",
    )


def _validate_document(value: object, label: str) -> dict:
    document = _object(value, label)
    for key in ("id", "title", "source_path"):
        _text(document.get(key), f"{label}.{key}")
    _require(document.get("synthetic") is True, f"{label} must be synthetic")
    _require(
        re.fullmatch(r"/knowledge/review/[a-z0-9-]+", document["source_path"]) is not None,
        f"{label}.source_path must use /knowledge/review/<document> with one document segment",
    )
    return document


def _validate_period(record: dict, weights: dict, label: str) -> None:
    counters = _object(record.get("counters"), f"{label}.counters")
    for key in _COUNTERS:
        _count(
            counters.get(key),
            f"{label}.{key}",
            positive=key in ("incidents_resolved", "first_response_count", "total_service_minutes"),
        )
    _require(
        counters["downtime_minutes"] <= counters["total_service_minutes"],
        f"{label}: downtime exceeds total service minutes",
    )
    _require(
        counters["incidents_resolved"] <= counters["opening_backlog"] + counters["incidents_opened"],
        f"{label}: resolutions exceed available incidents",
    )
    _require(
        counters["first_response_count"] <= counters["incidents_opened"],
        f"{label}: first responses exceed the newly opened cohort",
    )
    buckets = _object(counters.get("sla_by_priority"), f"{label}.sla_by_priority")
    _require(set(buckets) == set(weights), f"{label}: SLA priority buckets do not match weights")
    eligible = 0
    for priority, value in buckets.items():
        bucket = _object(value, f"{label}.{priority}")
        eligible += _count(bucket.get("eligible"), f"{label}.{priority}.eligible")
        met = _count(bucket.get("met"), f"{label}.{priority}.met")
        _require(met <= bucket["eligible"], f"{label}.{priority}: met exceeds eligible")
    _require(
        eligible == counters["incidents_resolved"],
        f"{label}: SLA eligibility must account for every resolved incident",
    )
    highlights = _list(record.get("highlights"), f"{label}.highlights")
    seen = set()
    impact = 0
    for value in highlights:
        highlight = _object(value, f"{label}.highlight")
        identifier = _text(highlight.get("id"), f"{label}.highlight.id")
        _require(identifier not in seen, f"{label}: duplicate incident highlight")
        seen.add(identifier)
        _require(highlight.get("synthetic") is True, f"{label}: highlight must be synthetic")
        priority = _text(highlight.get("priority"), f"{label}.highlight.priority")
        _require(priority in weights, f"{label}: unknown highlight priority")
        _text(highlight.get("summary"), f"{label}.highlight.summary")
        impact += _count(highlight.get("impact_minutes"), f"{label}.highlight.impact_minutes")
    _require(len(highlights) <= eligible, f"{label}: highlights exceed resolved incidents")
    _require(impact <= counters["downtime_minutes"], f"{label}: highlights exceed downtime")


def _validate_fixture(value: object) -> dict:
    data = _object(value, "fixture")
    _require(type(data.get("schema_version")) is int and data["schema_version"] == 1, "unsupported fixture schema")
    _require(data.get("synthetic") is True, "fixture must be synthetic")
    documents = [_validate_document(data.get(key), key) for key in _DOCUMENTS]
    dataset = data["dataset"]
    _require(dataset.get("classification") == _CLASSIFICATION, "fixture classification is not synthetic")
    for key in ("disclaimer", "effort_note"):
        _text(dataset.get(key), f"dataset.{key}")
    glossary = _object(data["kpi_glossary"].get("entries"), "kpi_glossary.entries")
    rules = _object(data["sla_rules"].get("rules"), "sla_rules.rules")
    _require(set(glossary) == set(_SPECS) == set(rules), "glossary and SLA rules must cover all five KPIs")
    for identifier, (unit, operator, _) in _SPECS.items():
        entry = _object(glossary[identifier], f"glossary.{identifier}")
        for key in ("name", "definition", "formula"):
            _text(entry.get(key), f"glossary.{identifier}.{key}")
        _require(entry.get("unit") == unit, f"{identifier}: invalid unit")
        fields = _list(entry.get("source_fields"), f"{identifier}.source_fields")
        _require(bool(fields), f"{identifier}: missing source fields")
        for field in fields:
            _text(field, f"{identifier}.source_fields")
        rule = _object(rules[identifier], f"rules.{identifier}")
        _require(rule.get("operator") == operator, f"{identifier}: invalid SLA operator")
        target = _decimal(rule.get("target"), f"{identifier}.target")
        if unit == "%":
            _require(target <= 100, f"{identifier}: percentage target exceeds 100")
        if unit == "incidents":
            _require(Fraction(target).denominator == 1, f"{identifier}: target must be an integer")
        role = _text(rule.get("responsible_role"), f"{identifier}.responsible_role")
        _require(role.startswith("Fictional "), f"{identifier}: responsible role must be fictional")
        for key in ("breach_action", "sustain_action"):
            _text(rule.get(key), f"{identifier}.{key}")
    weights = _object(data["sla_rules"].get("priority_weights"), "sla_rules.priority_weights")
    _require(set(weights) == {"P1", "P2", "P3"}, "expected P1, P2 and P3 priority weights")
    for priority, weight in weights.items():
        _decimal(weight, f"weight.{priority}", positive=True)
    _text(data["sla_rules"].get("policy"), "sla_rules.policy")
    _text(data["delivery_targets"].get("note"), "delivery_targets.note")
    template = data["report_template"]
    _validate_format(template.get("report_title"), {"country_name", "country", "month"}, "report_title")
    _validate_format(
        template.get("markdown"),
        {
            "title", "classification", "executive_summary", "kpi_table",
            "incidents_and_trends", "actions", "caveats", "source_glossary",
        },
        "report_template.markdown",
    )
    countries = _object(data.get("countries"), "countries")
    _require(bool(countries), "countries must not be empty")
    aliases = {}
    target_ids = set()
    for code, value in countries.items():
        _require(isinstance(code, str) and re.fullmatch(r"[A-Z]{2}", code) is not None, "invalid country code")
        country = _object(value, f"countries.{code}")
        name = _text(country.get("name"), f"{code}.name")
        _require(country.get("synthetic") is True, f"{code} must be synthetic")
        for key in ("baseline_hours", "time_saved_hours", "roi"):
            _require(key in country and country[key] is None, f"{code}.{key} must remain unknown (ask owner)")
        for alias in [code, name, *_list(country.get("aliases"), f"{code}.aliases")]:
            normalized = _country_key(alias)
            _require(normalized not in aliases or aliases[normalized] == code, "ambiguous country alias")
            aliases[normalized] = code
        targets = _list(country.get("delivery_targets"), f"{code}.delivery_targets")
        _require(bool(targets), f"{code}: missing synthetic delivery targets")
        for value in targets:
            target = _object(value, f"{code}.delivery_target")
            identifier = _text(target.get("id"), f"{code}.target.id")
            _require(identifier not in target_ids, "duplicate delivery target id")
            target_ids.add(identifier)
            _text(target.get("display_name"), f"{code}.target.display_name")
            _require(target.get("synthetic") is True, f"{code}: target must be synthetic")
            if target.get("channel") == "email":
                address = _text(target.get("address"), f"{code}.target.address")
                _require(
                    re.fullmatch(r"[^@\s]+@[^@\s]+\.example", address) is not None,
                    f"{code}: email targets must use a .example domain",
                )
            elif target.get("channel") == "teams":
                target_id = _text(target.get("target_id"), f"{code}.target.target_id")
                _require(
                    re.fullmatch(r"mock-teams-[a-z0-9-]+", target_id) is not None,
                    f"{code}: Teams targets must be mock IDs",
                )
            else:
                raise ValueError(f"Synthetic service review: {code}: unsupported delivery channel")
        periods = _object(country.get("periods"), f"{code}.periods")
        _require(bool(periods), f"{code}: no synthetic periods")
        for month, value in periods.items():
            _month(month)
            record = _validate_document(value, f"{code}.{month}")
            documents.append(record)
            _validate_period(record, weights, f"{code}.{month}")
        for month, record in periods.items():
            previous = periods.get(_previous_month(month))
            if previous is not None:
                before = previous["counters"]
                closing = before["opening_backlog"] + before["incidents_opened"] - before["incidents_resolved"]
                _require(
                    record["counters"]["opening_backlog"] == closing,
                    f"{code}.{month}: opening backlog disagrees with prior closing backlog",
                )
    for key in ("id", "source_path"):
        _require(len({document[key] for document in documents}) == len(documents), f"duplicate document {key}")
    return data


def _read_fixture() -> object:
    try:
        return json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Synthetic service review: cannot read the service-review fixture") from exc


def _load_fixture() -> dict:
    return _validate_fixture(_read_fixture())


def _country(data: dict, value: str) -> str:
    requested = _country_key(value)
    for code, country in data["countries"].items():
        if requested in {_country_key(alias) for alias in [code, country["name"], *country["aliases"]]}:
            return code
    raise ValueError(
        f"Synthetic service review: unsupported country {value!r}; "
        f"available countries: {', '.join(sorted(data['countries']))}"
    )


def _context(country: str, month: str) -> tuple[dict, str, str]:
    _country_key(country)
    period = _month(month)
    data = _load_fixture()
    code = _country(data, country)
    periods = data["countries"][code]["periods"]
    _require(
        period in periods,
        f"no synthetic data for {code} in {period}; available periods: {', '.join(sorted(periods))}",
    )
    return data, code, period


def _values(record: dict, weights: dict) -> dict[str, Fraction]:
    counters = record["counters"]
    buckets = counters["sla_by_priority"]
    weighted_met = sum(
        (Fraction(Decimal(weight)) * buckets[priority]["met"] for priority, weight in weights.items()),
        Fraction(0),
    )
    weighted_eligible = sum(
        (Fraction(Decimal(weight)) * buckets[priority]["eligible"] for priority, weight in weights.items()),
        Fraction(0),
    )
    return {
        "weighted_sla_pct": 100 * weighted_met / weighted_eligible,
        "availability_pct": Fraction(
            100 * (counters["total_service_minutes"] - counters["downtime_minutes"]),
            counters["total_service_minutes"],
        ),
        "mean_resolution_minutes": Fraction(counters["resolution_minutes_total"], counters["incidents_resolved"]),
        "mean_first_response_minutes": Fraction(counters["first_response_minutes_total"], counters["first_response_count"]),
        "backlog": Fraction(counters["opening_backlog"] + counters["incidents_opened"] - counters["incidents_resolved"]),
    }


def _present(value: Fraction, places: int) -> tuple[int | float, str]:
    precision = max(28, len(str(abs(value.numerator))) + len(str(value.denominator)) + places + 4)
    with localcontext(Context(prec=precision, rounding=ROUND_HALF_UP)):
        decimal = Decimal(value.numerator) / Decimal(value.denominator)
        rounded = decimal.quantize(Decimal(1).scaleb(-places))
        if rounded == 0:
            rounded = abs(rounded)
        display = f"{rounded:.{places}f}"
        if places == 0:
            return int(rounded), display
        number = float(rounded)
        _require(isfinite(number), "numeric value is too large for a finite JSON number")
        return number, display


def _status(value: Fraction, rule: dict) -> str:
    # Fraction(Decimal(...)) preserves every threshold digit before comparison.
    threshold = Fraction(Decimal(rule["target"]))
    passed = value >= threshold if rule["operator"] == ">=" else value <= threshold
    return "pass" if passed else "breach"


def _source(document: dict) -> dict:
    return {
        "id": document["id"],
        "title": document["title"],
        "source_path": document["source_path"],
        "synthetic": True,
    }


def _comparison(
    identifier: str,
    current: Fraction,
    previous_values: dict[str, Fraction] | None,
    previous_record: dict | None,
    previous_month: str,
    rule: dict,
) -> dict:
    unit, operator, places = _SPECS[identifier]
    result: dict = {
        "available": previous_values is not None,
        "previous_month": previous_month,
        "previous_value": None,
        "previous_display_value": None,
        "previous_status": None,
        "delta": None,
        "delta_display_value": None,
        "delta_unit": "percentage points" if unit == "%" else unit,
        "direction": None,
        "assessment": None,
        "source_path": None,
        "reason": f"No synthetic counters for {previous_month}; no substitute period used.",
    }
    if previous_values is not None and previous_record is not None:
        previous = previous_values[identifier]
        delta = current - previous
        result["previous_value"], result["previous_display_value"] = _present(previous, places)
        result["delta"], _ = _present(delta, places)
        _, absolute_delta = _present(abs(delta), places)
        result["delta_display_value"] = ("+" if delta > 0 else "-" if delta < 0 else "") + absolute_delta
        result["previous_status"] = _status(previous, rule)
        result["direction"] = "up" if delta > 0 else "down" if delta < 0 else "unchanged"
        improving = delta > 0 if operator == ">=" else delta < 0
        result["assessment"] = "unchanged" if delta == 0 else "improved" if improving else "worsened"
        result["source_path"] = previous_record["source_path"]
        result["reason"] = None
    return result


def _facts(data: dict, code: str, month: str) -> dict:
    country = data["countries"][code]
    record = country["periods"][month]
    previous_month = _previous_month(month)
    previous_record = country["periods"].get(previous_month)
    weights = data["sla_rules"]["priority_weights"]
    values = _values(record, weights)
    previous_values = _values(previous_record, weights) if previous_record is not None else None
    sources = [_source(data[key]) for key in ("dataset", "kpi_glossary", "sla_rules")]
    sources.append(_source(record))
    if previous_record is not None:
        sources.append(_source(previous_record))
    kpis = []
    for identifier, (unit, _, places) in _SPECS.items():
        entry = data["kpi_glossary"]["entries"][identifier]
        rule = data["sla_rules"]["rules"][identifier]
        value, display = _present(values[identifier], places)
        target, target_display = _present(Fraction(Decimal(rule["target"])), places)
        kpis.append({
            "id": identifier,
            "synthetic": True,
            "name": entry["name"],
            "definition": entry["definition"],
            "value": value,
            "display_value": display,
            "exact_value": {
                "numerator": values[identifier].numerator,
                "denominator": values[identifier].denominator,
            },
            "unit": unit,
            "formula": entry["formula"],
            "source_fields": list(entry["source_fields"]),
            "source_path": record["source_path"],
            "sources": [source["source_path"] for source in sources],
            "target": {
                "operator": rule["operator"],
                "value": target,
                "display_value": target_display,
                "exact_decimal": rule["target"],
                "unit": unit,
                "source_path": data["sla_rules"]["source_path"],
            },
            "status": _status(values[identifier], rule),
            "comparison": _comparison(
                identifier, values[identifier], previous_values, previous_record,
                previous_month, rule,
            ),
        })
    return {
        "synthetic": True,
        "classification": _CLASSIFICATION,
        "dataset_id": data["dataset"]["id"],
        "disclaimer": data["dataset"]["disclaimer"],
        "country": code,
        "country_name": country["name"],
        "month": month,
        "previous_month": previous_month,
        "comparison_available": previous_record is not None,
        "baseline_hours": None,
        "time_saved_hours": None,
        "roi": None,
        "effort_note": data["dataset"]["effort_note"],
        "raw_counters": deepcopy(record["counters"]),
        "highlights": deepcopy(record["highlights"]),
        "kpis": kpis,
        "sources": sources,
    }


def get_service_kpis(country: str, month: str) -> dict:
    """Return synthetic counters, five KPI facts, SLA decisions and comparisons.

    ``value`` is rounded for JSON/display; ``exact_value`` is its unrounded
    numerator/denominator. Invalid inputs or fixtures raise ValueError.
    """
    data, code, period = _context(country, month)
    return _facts(data, code, period)


def _citation(source: dict) -> str:
    return f"[{source['title']}]({source['source_path']})"


def _comparison_text(kpi: dict) -> str:
    comparison = kpi["comparison"]
    if not comparison["available"]:
        return comparison["reason"]
    return (
        f"{comparison['previous_month']}: {comparison['previous_display_value']} {kpi['unit']}; "
        f"{comparison['delta_display_value']} {comparison['delta_unit']} "
        f"({comparison['direction']}; {comparison['assessment']}) "
        f"[Prior counters]({comparison['source_path']})"
    )


def _kpi_table(kpis: list[dict]) -> str:
    lines = [
        "| KPI | Value | Unit | SLA target | Status | Prior-month comparison | Evidence |",
        "| --- | ---: | --- | --- | --- | --- | --- |",
    ]
    for kpi in kpis:
        target = kpi["target"]
        lines.append(
            f"| {kpi['name']} | {kpi['display_value']} | {kpi['unit']} | "
            f"{target['operator']} {target['display_value']} {target['unit']} | "
            f"{kpi['status'].upper()} | {_comparison_text(kpi)} | "
            f"[Counters]({kpi['source_path']}); [SLA rules]({target['source_path']}) |"
        )
    return "\n".join(lines)


def build_review_pack(country: str, month: str) -> dict:
    """Render the fixture template from the same facts as get_service_kpis.

    Actions are fictional proposals only. Nothing is persisted, sent or changed.
    Baseline effort, time savings and ROI remain unknown.
    """
    data, code, period = _context(country, month)
    facts = _facts(data, code, period)
    kpis = facts["kpis"]
    record = data["countries"][code]["periods"][period]
    template = data["report_template"]
    rules = data["sla_rules"]
    sources = [*facts["sources"], _source(template)]
    actions = []
    for kpi in kpis:
        rule = rules["rules"][kpi["id"]]
        breached = kpi["status"] == "breach"
        actions.append({
            "id": f"SYN-{code}-{period}-{kpi['id']}",
            "synthetic": True,
            "kpi_id": kpi["id"],
            "kpi_status": kpi["status"],
            "priority": "corrective" if breached else "monitor",
            "status": "proposed_only",
            "responsible_role": f"{rule['responsible_role']} ({code})",
            "action": rule["breach_action" if breached else "sustain_action"],
            "due": "Before the next synthetic monthly review",
            "sources": [record["source_path"], rules["source_path"]],
        })
    breached_names = [kpi["name"] for kpi in kpis if kpi["status"] == "breach"]
    summary = (
        f"{facts['disclaimer']}\n\n"
        f"{len(kpis) - len(breached_names)} of {len(kpis)} checks pass; "
        f"{len(breached_names)} breach. "
        f"Breached checks: {', '.join(breached_names) if breached_names else 'none'}. "
        f"{_citation(record)}; {_citation(rules)}."
    )
    counters = facts["raw_counters"]
    incidents = [
        f"Synthetic opening backlog: {counters['opening_backlog']}; "
        f"incidents opened: {counters['incidents_opened']}; "
        f"incidents resolved: {counters['incidents_resolved']}; "
        f"closing backlog: {kpis[-1]['display_value']}. {_citation(record)}.",
        "Synthetic highlights are an illustrative subset, not an exhaustive incident ledger:",
    ]
    incidents.extend(
        f"- `{item['id']}` ({item['priority']}): {item['summary']} "
        f"Impact: {item['impact_minutes']} minutes. {_citation(record)}."
        for item in facts["highlights"]
    )
    incidents.append("\nPeriod-over-period trends (no causal inference):")
    incidents.extend(f"- {kpi['name']}: {_comparison_text(kpi)}." for kpi in kpis)
    action_text = "\n".join(
        f"- **{action['responsible_role']}** [{action['priority']}; proposed only]: "
        f"{action['action']} Due: {action['due']}. "
        f"[SLA rules]({rules['source_path']}); [Counters]({record['source_path']})."
        for action in actions
    )
    caveats = (
        f"- {_CLASSIFICATION}. No production performance or contractual claim is made.\n"
        "- KPI values and deltas are rounded for display only. SLA status and trend direction "
        "use exact, unrounded ratios and Decimal thresholds; a displayed boundary can still breach. "
        "Deltas use unrounded values, not subtraction of rounded values.\n"
        "- First-response means cover only newly opened incidents with a recorded response. "
        "Resolution means cover the resolved cohort, including opening backlog.\n"
        "- Missing prior-month data remains unavailable, never zero or another month's data. "
        "Invalid counters and zero denominators raise ValueError.\n"
        f"- {facts['effort_note']} {_citation(data['dataset'])}.\n"
        "- Proposed actions only: no ticket actions, sends, model calls or persistence occur here.\n"
        f"- Rendered from {_citation(template)} using {_citation(rules)}."
    )
    glossary = [_citation(source) for source in sources]
    source_glossary = "\n".join(f"- {citation}" for citation in glossary)
    source_glossary += "\n\n" + "\n".join(
        f"- **{kpi['name']} ({kpi['unit']})**: {kpi['definition']} "
        f"Formula: `{kpi['formula']}`. {_citation(data['kpi_glossary'])}."
        for kpi in kpis
    )
    title = template["report_title"].format(
        country_name=facts["country_name"], country=code, month=period,
    )
    markdown = template["markdown"].format(
        title=title,
        classification=_CLASSIFICATION,
        executive_summary=summary,
        kpi_table=_kpi_table(kpis),
        incidents_and_trends="\n\n".join(incidents),
        actions=action_text,
        caveats=caveats,
        source_glossary=source_glossary,
    )
    return {
        **facts,
        "title": title,
        "markdown": markdown,
        "actions": actions,
        "sources": sources,
        "template_source_path": template["source_path"],
        "sla_rules_source_path": rules["source_path"],
    }


def get_delivery_targets(country: str) -> list[dict]:
    """Return synthetic .example email and mock Teams routing metadata only."""
    _country_key(country)
    data = _load_fixture()
    code = _country(data, country)
    return [
        {
            **deepcopy(target),
            "country": code,
            "classification": _CLASSIFICATION,
            "source_path": data["delivery_targets"]["source_path"],
            "delivery_note": data["delivery_targets"]["note"],
        }
        for target in data["countries"][code]["delivery_targets"]
    ]


def _document(data: dict, metadata: dict, content: str) -> dict:
    return {
        **_source(metadata),
        "classification": _CLASSIFICATION,
        "content": f"> {_CLASSIFICATION}\n\n{data['dataset']['disclaimer']}\n\n{content}",
    }


def knowledge_documents() -> list[dict]:
    """Return synthetic evidence at /knowledge/review/<document>, one segment."""
    data = _load_fixture()
    baseline = {
        code: {"baseline_hours": None, "time_saved_hours": None, "roi": None}
        for code in sorted(data["countries"])
    }
    documents = [_document(
        data, data["dataset"],
        data["dataset"]["effort_note"] + "\n\n" + json.dumps(baseline, indent=2, sort_keys=True),
    )]
    glossary = data["kpi_glossary"]
    documents.append(_document(data, glossary, "\n\n".join(
        f"## {entry['name']} ({entry['unit']})\n\n{entry['definition']}\n\n"
        f"Formula: `{entry['formula']}`.\n\nRaw source fields: {', '.join(entry['source_fields'])}."
        for entry in glossary["entries"].values()
    )))
    rules = data["sla_rules"]
    rule_text = [
        rules["policy"],
        "Priority weights: " + ", ".join(f"{key}={value}" for key, value in rules["priority_weights"].items()),
    ]
    for identifier, (unit, _, _) in _SPECS.items():
        rule = rules["rules"][identifier]
        rule_text.append(
            f"- {glossary['entries'][identifier]['name']}: {rule['operator']} {rule['target']} {unit}. "
            f"Responsible role: {rule['responsible_role']}. "
            f"On breach: {rule['breach_action']} On pass: {rule['sustain_action']}"
        )
    documents.append(_document(data, rules, "\n\n".join(rule_text)))
    template = data["report_template"]
    documents.append(_document(
        data, template, f"Title template: {template['report_title']}\n\n{template['markdown']}",
    ))
    targets = {
        code: deepcopy(data["countries"][code]["delivery_targets"])
        for code in sorted(data["countries"])
    }
    documents.append(_document(
        data, data["delivery_targets"],
        data["delivery_targets"]["note"] + "\n\n" + json.dumps(targets, indent=2, sort_keys=True),
    ))
    for code in sorted(data["countries"]):
        for month, record in sorted(data["countries"][code]["periods"].items()):
            facts = _facts(data, code, month)
            content = (
                "Raw synthetic operational evidence:\n\n```json\n"
                + json.dumps(
                    {"counters": facts["raw_counters"], "highlights": facts["highlights"]},
                    indent=2, sort_keys=True,
                )
                + "\n```\n\nDeterministically calculated facts:\n\n"
                + _kpi_table(facts["kpis"])
                + f"\n\n{_citation(glossary)}; {_citation(rules)}."
            )
            documents.append(_document(data, record, content))
    return documents
