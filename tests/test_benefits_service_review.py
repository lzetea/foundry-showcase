"""Isolated, standard-library tests for the synthetic service-review domain."""

import importlib.util
import json
import re
import sys
import unittest
from copy import deepcopy
from decimal import Inexact, ROUND_DOWN, Rounded, localcontext
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
_PACKAGE_PATH = _ROOT / "agents" / "benefits" / "07_service_review"
_FIXTURE_PATH = _ROOT / "data" / "contoso-benefits" / "service_review.json"
_PACKAGE_NAME = "_isolated_contoso_service_review"
_SPEC = importlib.util.spec_from_file_location(
    _PACKAGE_NAME,
    _PACKAGE_PATH / "__init__.py",
    submodule_search_locations=[str(_PACKAGE_PATH)],
)
if _SPEC is None or _SPEC.loader is None:
    raise RuntimeError("Cannot load the owned synthetic service-review package")
api = importlib.util.module_from_spec(_SPEC)
sys.modules[_PACKAGE_NAME] = api
_SPEC.loader.exec_module(api)
domain = sys.modules[f"{_PACKAGE_NAME}.domain"]

_IDS = (
    "weighted_sla_pct",
    "availability_pct",
    "mean_resolution_minutes",
    "mean_first_response_minutes",
    "backlog",
)
_TARGETS = {
    "weighted_sla_pct": ("%", ">=", "95"),
    "availability_pct": ("%", ">=", "99.5"),
    "mean_resolution_minutes": ("minutes", "<=", "240"),
    "mean_first_response_minutes": ("minutes", "<=", "30"),
    "backlog": ("incidents", "<=", "20"),
}
# Independent expected ratios, presentation values and decisions, in _IDS order.
_EXPECTED = {
    ("ES", "2026-08"): (
        (Fraction(92), 92.0, "breach"),
        (Fraction(44496 * 100, 44640), 99.68, "pass"),
        (Fraction(270), 270.0, "breach"),
        (Fraction(35), 35.0, "breach"),
        (Fraction(20), 20, "pass"),
    ),
    ("ES", "2026-09"): (
        (Fraction(22100, 225), 98.22, "pass"),
        (Fraction(42900 * 100, 43200), 99.31, "breach"),
        (Fraction(220), 220.0, "pass"),
        (Fraction(25), 25.0, "pass"),
        (Fraction(15), 15, "pass"),
    ),
    ("BR", "2026-08"): (
        (Fraction(20500, 210), 97.62, "pass"),
        (Fraction(44194 * 100, 44640), 99.0, "breach"),
        (Fraction(240), 240.0, "pass"),
        (Fraction(30), 30.0, "pass"),
        (Fraction(40), 40, "breach"),
    ),
    ("BR", "2026-09"): (
        (Fraction(24200, 265), 91.32, "breach"),
        (Fraction(43080 * 100, 43200), 99.72, "pass"),
        (Fraction(270), 270.0, "breach"),
        (Fraction(20), 20.0, "pass"),
        (Fraction(45), 45, "breach"),
    ),
    ("FR", "2026-08"): (
        (Fraction(13000, 135), 96.30, "pass"),
        (Fraction(44580 * 100, 44640), 99.87, "pass"),
        (Fraction(180), 180.0, "pass"),
        (Fraction(36), 36.0, "breach"),
        (Fraction(15), 15, "pass"),
    ),
    ("FR", "2026-09"): (
        (Fraction(95), 95.0, "pass"),
        (Fraction(42960 * 100, 43200), 99.44, "breach"),
        (Fraction(180), 180.0, "pass"),
        (Fraction(30), 30.0, "pass"),
        (Fraction(10), 10, "pass"),
    ),
}
_DELTAS = {
    "ES": (
        (6.22, "+6.22", "up", "improved"),
        (-0.37, "-0.37", "down", "worsened"),
        (-50.0, "-50.00", "down", "improved"),
        (-10.0, "-10.00", "down", "improved"),
        (-5, "-5", "down", "improved"),
    ),
    "BR": (
        (-6.30, "-6.30", "down", "worsened"),
        (0.72, "+0.72", "up", "improved"),
        (30.0, "+30.00", "up", "worsened"),
        (-10.0, "-10.00", "down", "improved"),
        (5, "+5", "up", "worsened"),
    ),
    "FR": (
        (-1.30, "-1.30", "down", "worsened"),
        (-0.42, "-0.42", "down", "worsened"),
        (0.0, "0.00", "unchanged", "unchanged"),
        (-6.0, "-6.00", "down", "improved"),
        (-5, "-5", "down", "improved"),
    ),
}


def _kpis(result: dict) -> dict:
    return {kpi["id"]: kpi for kpi in result["kpis"]}


def _replace(data: dict, path: tuple, value: object) -> None:
    cursor = data
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value


class ServiceReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))

    def assert_json(self, value):
        self.assertEqual(json.loads(json.dumps(value, allow_nan=False)), value)

    def boundary_fixture(self):
        data = deepcopy(self.fixture)
        record = data["countries"]["ES"]["periods"]["2026-08"]
        data["countries"]["ES"]["periods"] = {"2026-08": record}
        record["highlights"] = []
        record["counters"] = {
            "opening_backlog": 0,
            "incidents_opened": 10000000,
            "incidents_resolved": 10000000,
            "resolution_minutes_total": 2400000000,
            "first_response_count": 10000000,
            "first_response_minutes_total": 300000000,
            "total_service_minutes": 10000000,
            "downtime_minutes": 50000,
            "sla_by_priority": {
                "P1": {"eligible": 0, "met": 0},
                "P2": {"eligible": 0, "met": 0},
                "P3": {"eligible": 10000000, "met": 9500000},
            },
        }
        return data

    def test_exact_public_exports(self):
        self.assertEqual(
            api.__all__,
            ["get_service_kpis", "build_review_pack", "get_delivery_targets", "knowledge_documents"],
        )
        self.assertEqual(api.__all__, domain.__all__)
        for name in api.__all__:
            self.assertIs(getattr(api, name), getattr(domain, name))

    def test_all_six_periods_have_exact_calculated_values_and_thresholds(self):
        self.assertEqual(set(self.fixture["countries"]), {"ES", "BR", "FR"})
        for (country, month), expected in _EXPECTED.items():
            with self.subTest(country=country, month=month):
                result = api.get_service_kpis(country, month)
                self.assertEqual(result["country"], country)
                self.assertEqual(result["month"], month)
                self.assertIs(result["synthetic"], True)
                self.assertEqual(tuple(kpi["id"] for kpi in result["kpis"]), _IDS)
                self.assertEqual({kpi["status"] for kpi in result["kpis"]}, {"pass", "breach"})
                for kpi, (exact, value, status) in zip(result["kpis"], expected):
                    unit, operator, target = _TARGETS[kpi["id"]]
                    ratio = kpi["exact_value"]
                    self.assertEqual(Fraction(ratio["numerator"], ratio["denominator"]), exact)
                    self.assertEqual(kpi["value"], value)
                    places = 0 if kpi["id"] == "backlog" else 2
                    self.assertEqual(kpi["display_value"], f"{value:.{places}f}")
                    self.assertEqual(kpi["unit"], unit)
                    self.assertEqual(kpi["target"]["operator"], operator)
                    self.assertEqual(kpi["target"]["exact_decimal"], target)
                    self.assertEqual(kpi["target"]["value"], float(target))
                    self.assertEqual(kpi["target"]["unit"], unit)
                    self.assertEqual(kpi["status"], status)
                    entry = self.fixture["kpi_glossary"]["entries"][kpi["id"]]
                    self.assertEqual(kpi["formula"], entry["formula"])
                    self.assertEqual(kpi["definition"], entry["definition"])
                    self.assertEqual(kpi["source_fields"], entry["source_fields"])
                    self.assertEqual(kpi["source_path"], f"/knowledge/review/operations-{country.lower()}-{month}")
                    self.assertTrue(kpi["synthetic"])
                self.assert_json(result)

    def test_all_six_reports_use_the_identical_facts_and_numbers(self):
        headings = (
            "## Executive summary", "## KPI / SLA table", "## Incidents and trends",
            "## Proposed actions (fictional roles only)", "## Caveats", "## Source glossary",
        )
        for country, month in _EXPECTED:
            with self.subTest(country=country, month=month):
                facts = api.get_service_kpis(country, month)
                pack = api.build_review_pack(country, month)
                self.assertIs(pack["synthetic"], True)
                self.assertEqual(pack["country"], country)
                self.assertEqual(pack["month"], month)
                self.assertEqual(pack["kpis"], facts["kpis"])
                self.assertEqual(pack["raw_counters"], facts["raw_counters"])
                self.assertTrue({"title", "country", "month", "markdown", "kpis", "actions", "sources"} <= pack.keys())
                markdown = pack["markdown"]
                self.assertTrue(markdown.startswith(f"# {pack['title']}\n"))
                positions = [markdown.index(heading) for heading in headings]
                self.assertEqual(positions, sorted(positions))
                for kpi in facts["kpis"]:
                    target = kpi["target"]
                    row = (
                        f"| {kpi['name']} | {kpi['display_value']} | {kpi['unit']} | "
                        f"{target['operator']} {target['display_value']} {target['unit']} | "
                        f"{kpi['status'].upper()} |"
                    )
                    self.assertIn(row, markdown)
                    self.assertIn(kpi["formula"], markdown)
                    self.assertIn(kpi["definition"], markdown)
                breaches = sum(kpi["status"] == "breach" for kpi in facts["kpis"])
                self.assertIn(f"{5 - breaches} of 5 checks pass; {breaches} breach.", markdown)
                for highlight in facts["highlights"]:
                    self.assertIn(highlight["id"], markdown)
                    self.assertIn(highlight["summary"], markdown)
                    self.assertIn(f"Impact: {highlight['impact_minutes']} minutes.", markdown)
                self.assertNotRegex(markdown, r"\{(?:title|kpi_table|actions|source_glossary)\}")
                self.assert_json(pack)

    def test_september_comparisons_include_direction_availability_and_prior_values(self):
        for country, deltas in _DELTAS.items():
            with self.subTest(country=country):
                result = api.get_service_kpis(country, "2026-09")
                self.assertTrue(result["comparison_available"])
                self.assertEqual(result["previous_month"], "2026-08")
                pack = api.build_review_pack(country, "2026-09")
                for index, (kpi, (delta, display, direction, assessment)) in enumerate(zip(result["kpis"], deltas)):
                    comparison = kpi["comparison"]
                    self.assertTrue(comparison["available"])
                    self.assertIsNone(comparison["reason"])
                    self.assertEqual(comparison["previous_month"], "2026-08")
                    self.assertEqual(comparison["previous_value"], _EXPECTED[(country, "2026-08")][index][1])
                    self.assertEqual(comparison["previous_status"], _EXPECTED[(country, "2026-08")][index][2])
                    self.assertEqual(comparison["delta"], delta)
                    self.assertEqual(comparison["delta_display_value"], display)
                    self.assertEqual(comparison["direction"], direction)
                    self.assertEqual(comparison["assessment"], assessment)
                    self.assertEqual(comparison["source_path"], f"/knowledge/review/operations-{country.lower()}-2026-08")
                    self.assertEqual(comparison["delta_unit"], "percentage points" if kpi["unit"] == "%" else kpi["unit"])
                    self.assertIn(
                        f"{display} {comparison['delta_unit']} ({direction}; {assessment})",
                        pack["markdown"],
                    )

    def test_august_comparisons_are_unknown_not_zero(self):
        for country in ("ES", "BR", "FR"):
            result = api.get_service_kpis(country, "2026-08")
            self.assertFalse(result["comparison_available"])
            for kpi in result["kpis"]:
                comparison = kpi["comparison"]
                self.assertFalse(comparison["available"])
                self.assertEqual(comparison["previous_month"], "2026-07")
                for key in (
                    "previous_value", "previous_display_value", "previous_status",
                    "delta", "delta_display_value", "direction", "assessment", "source_path",
                ):
                    self.assertIsNone(comparison[key])
                self.assertIn("No synthetic counters for 2026-07", comparison["reason"])
            self.assertNotIn(
                f"/knowledge/review/operations-{country.lower()}-2026-07",
                api.build_review_pack(country, "2026-08")["markdown"],
            )

    def test_missing_previous_month_never_substitutes_an_older_period(self):
        data = deepcopy(self.fixture)
        periods = data["countries"]["ES"]["periods"]
        older = periods.pop("2026-08")
        older["id"] = "synthetic-service-review-es-2026-07"
        older["title"] = "Synthetic Spain operational counters - 2026-07"
        older["source_path"] = "/knowledge/review/operations-es-2026-07"
        periods["2026-07"] = older
        with patch.object(domain, "_read_fixture", return_value=data):
            result = api.get_service_kpis("ES", "2026-09")
        self.assertFalse(result["comparison_available"])
        for kpi in result["kpis"]:
            self.assertIsNone(kpi["comparison"]["delta"])
            self.assertEqual(kpi["comparison"]["previous_month"], "2026-08")

    def test_country_aliases_include_accents_and_case(self):
        aliases = {
            "ES": ["ES", " esp ", "Spain", "ESPA\u00d1A", "Espan\u0303a", "Espanha"],
            "BR": ["BR", " bra ", "bRaZiL", "Brasil"],
            "FR": ["FR", " fra ", "France", "Francia", "Fran\u00e7a", "Franc\u0327a"],
        }
        for country, names in aliases.items():
            expected = api.get_service_kpis(country, "2026-09")
            for name in names:
                with self.subTest(alias=name):
                    self.assertEqual(api.get_service_kpis(name, "2026-09"), expected)
                    self.assertEqual(api.build_review_pack(name, "2026-09")["country"], country)
                    self.assertTrue(all(target["country"] == country for target in api.get_delivery_targets(name)))

    def test_invalid_and_missing_country_values_raise_value_error(self):
        for country in ("", " ", "DE", "Portugal", "Spanish", None, 0, False, ["ES"], b"ES"):
            with self.subTest(country=country):
                with self.assertRaises(ValueError):
                    api.get_service_kpis(country, "2026-09")
                with self.assertRaises(ValueError):
                    api.build_review_pack(country, "2026-09")
                with self.assertRaises(ValueError):
                    api.get_delivery_targets(country)

    def test_invalid_and_missing_month_values_raise_value_error(self):
        months = (
            "", " ", "2026-9", "2026-09-01", "09-2026", "2026-00",
            "2026-13", "0000-01", "99999-12", "\uff12\uff10\uff12\uff16-09",
            None, 202609, False, [], "2026-09\n", " 2026-09", "2026-09 ",
        )
        for month in months:
            with self.subTest(month=month):
                with self.assertRaises(ValueError):
                    api.get_service_kpis("ES", month)
                with self.assertRaises(ValueError):
                    api.build_review_pack("ES", month)

    def test_valid_but_unavailable_periods_raise_value_error(self):
        for country in ("ES", "BR", "FR"):
            for month in ("2026-07", "2026-10", "2025-09", "2027-09", "0001-01"):
                with self.subTest(country=country, month=month):
                    with self.assertRaisesRegex(ValueError, "no synthetic data"):
                        api.get_service_kpis(country, month)
                    with self.assertRaisesRegex(ValueError, "no synthetic data"):
                        api.build_review_pack(country, month)

    def test_required_python_arguments_cannot_be_omitted(self):
        self.assertRaises(TypeError, api.get_service_kpis)
        self.assertRaises(TypeError, api.get_service_kpis, "ES")
        self.assertRaises(TypeError, api.build_review_pack)
        self.assertRaises(TypeError, api.build_review_pack, "ES")
        self.assertRaises(TypeError, api.get_delivery_targets)

    def test_exact_raw_ratio_boundaries_are_not_classified_after_rounding(self):
        changes = (
            ("weighted_sla_pct", ("sla_by_priority", "P3", "met"), 9500000, ("breach", "pass", "pass"), 95.0),
            ("availability_pct", ("downtime_minutes",), 50000, ("pass", "pass", "breach"), 99.5),
            ("mean_resolution_minutes", ("resolution_minutes_total",), 2400000000, ("pass", "pass", "breach"), 240.0),
            ("mean_first_response_minutes", ("first_response_minutes_total",), 300000000, ("pass", "pass", "breach"), 30.0),
        )
        for identifier, path, center, statuses, display in changes:
            for offset, status in zip((-1, 0, 1), statuses):
                with self.subTest(kpi=identifier, offset=offset):
                    data = self.boundary_fixture()
                    counters = data["countries"]["ES"]["periods"]["2026-08"]["counters"]
                    _replace(counters, path, center + offset)
                    with patch.object(domain, "_read_fixture", return_value=data):
                        facts = api.get_service_kpis("ES", "2026-08")
                        pack = api.build_review_pack("ES", "2026-08")
                    kpi = _kpis(facts)[identifier]
                    self.assertEqual(kpi["value"], display)
                    self.assertEqual(kpi["status"], status)
                    self.assertEqual(pack["kpis"], facts["kpis"])
                    self.assertIn("a displayed boundary can still breach", pack["markdown"])

    def test_decimal_threshold_digits_are_preserved_beyond_float_precision(self):
        cases = (
            ("weighted_sla_pct", "92", "pass"),
            ("weighted_sla_pct", "92.0000000000000000000000000001", "breach"),
            ("weighted_sla_pct", "91.9999999999999999999999999999", "pass"),
            ("availability_pct", "99.5", "pass"),
            ("availability_pct", "99.5000000000000000000000000001", "breach"),
            ("availability_pct", "99.4999999999999999999999999999", "pass"),
            ("mean_resolution_minutes", "270", "pass"),
            ("mean_resolution_minutes", "269.9999999999999999999999999999", "breach"),
            ("mean_resolution_minutes", "270.0000000000000000000000000001", "pass"),
            ("mean_first_response_minutes", "35", "pass"),
            ("mean_first_response_minutes", "34.9999999999999999999999999999", "breach"),
            ("mean_first_response_minutes", "35.0000000000000000000000000001", "pass"),
            ("backlog", "19", "breach"),
            ("backlog", "20", "pass"),
            ("backlog", "21", "pass"),
        )
        for identifier, target, status in cases:
            with self.subTest(kpi=identifier, target=target):
                data = deepcopy(self.fixture)
                counters = data["countries"]["ES"]["periods"]["2026-08"]["counters"]
                counters["total_service_minutes"] = 100000
                counters["downtime_minutes"] = 500
                data["sla_rules"]["rules"][identifier]["target"] = target
                with patch.object(domain, "_read_fixture", return_value=data):
                    kpi = _kpis(api.get_service_kpis("ES", "2026-08"))[identifier]
                self.assertEqual(kpi["status"], status)
                self.assertEqual(kpi["target"]["exact_decimal"], target)
                self.assert_json(kpi)

    def test_weighted_sla_uses_weighted_counts_not_mean_bucket_percentages(self):
        data = deepcopy(self.fixture)
        data["sla_rules"]["priority_weights"] = {"P1": "0.1", "P2": "0.2", "P3": "0.3"}
        with patch.object(domain, "_read_fixture", return_value=data):
            result = api.get_service_kpis("ES", "2026-08")
            documents = api.knowledge_documents()
        kpi = _kpis(result)["weighted_sla_pct"]
        self.assertEqual(kpi["exact_value"], {"numerator": 474, "denominator": 5})
        self.assertEqual(kpi["value"], 94.8)
        self.assertEqual(kpi["status"], "breach")
        self.assertIn("P1=0.1, P2=0.2, P3=0.3", next(doc["content"] for doc in documents if doc["source_path"].endswith("/sla-rules")))

    def test_first_response_mean_uses_responded_cohort_not_opened_or_resolved(self):
        data = deepcopy(self.fixture)
        counters = data["countries"]["ES"]["periods"]["2026-08"]["counters"]
        counters["first_response_count"] = 50
        counters["first_response_minutes_total"] = 1250
        with patch.object(domain, "_read_fixture", return_value=data):
            result = api.get_service_kpis("ES", "2026-08")
        self.assertEqual(_kpis(result)["mean_first_response_minutes"]["value"], 25.0)
        self.assertEqual(_kpis(result)["mean_first_response_minutes"]["status"], "pass")

    def test_delta_is_computed_before_rounding_and_direction_is_not_lost(self):
        data = deepcopy(self.fixture)
        periods = data["countries"]["ES"]["periods"]
        for month, downtime in (("2026-08", 4996), ("2026-09", 5004)):
            periods[month]["counters"]["total_service_minutes"] = 1000000
            periods[month]["counters"]["downtime_minutes"] = downtime
        with patch.object(domain, "_read_fixture", return_value=data):
            kpi = _kpis(api.get_service_kpis("ES", "2026-09"))["availability_pct"]
        self.assertEqual(kpi["value"], 99.5)
        self.assertEqual(kpi["comparison"]["previous_value"], 99.5)
        self.assertEqual(kpi["comparison"]["delta"], 0.0)
        self.assertEqual(kpi["comparison"]["delta_display_value"], "-0.00")
        self.assertEqual(kpi["comparison"]["direction"], "down")
        self.assertEqual(kpi["comparison"]["assessment"], "worsened")
        self.assertEqual(kpi["status"], "breach")
        self.assertEqual(kpi["comparison"]["previous_status"], "pass")

    def test_delta_is_not_subtraction_of_display_values(self):
        data = deepcopy(self.fixture)
        periods = data["countries"]["ES"]["periods"]
        for month, downtime in (("2026-08", 5010), ("2026-09", 5080)):
            periods[month]["counters"]["total_service_minutes"] = 1000000
            periods[month]["counters"]["downtime_minutes"] = downtime
        with patch.object(domain, "_read_fixture", return_value=data):
            kpi = _kpis(api.get_service_kpis("ES", "2026-09"))["availability_pct"]
        self.assertEqual(kpi["value"], 99.49)
        self.assertEqual(kpi["comparison"]["previous_value"], 99.5)
        self.assertEqual(kpi["comparison"]["delta"], -0.01)
        self.assertEqual(kpi["comparison"]["delta_display_value"], "-0.01")

    def test_zero_denominators_raise_value_error_not_zero_division_or_success(self):
        for field in ("total_service_minutes", "incidents_resolved", "first_response_count"):
            data = deepcopy(self.fixture)
            data["countries"]["ES"]["periods"]["2026-08"]["counters"][field] = 0
            with self.subTest(field=field), patch.object(domain, "_read_fixture", return_value=data):
                with self.assertRaisesRegex(ValueError, field):
                    api.get_service_kpis("ES", "2026-08")
                with self.assertRaises(ValueError):
                    api.build_review_pack("ES", "2026-08")
                with self.assertRaises(ValueError):
                    api.knowledge_documents()
        data = deepcopy(self.fixture)
        for bucket in data["countries"]["ES"]["periods"]["2026-08"]["counters"]["sla_by_priority"].values():
            bucket.update(eligible=0, met=0)
        with patch.object(domain, "_read_fixture", return_value=data):
            with self.assertRaisesRegex(ValueError, "SLA eligibility"):
                api.get_service_kpis("ES", "2026-08")

    def test_zero_numerators_and_empty_priority_buckets_are_valid(self):
        data = self.boundary_fixture()
        record = data["countries"]["ES"]["periods"]["2026-08"]
        counters = record["counters"]
        counters["sla_by_priority"]["P3"]["met"] = 0
        counters["downtime_minutes"] = counters["total_service_minutes"]
        counters["resolution_minutes_total"] = 0
        counters["first_response_minutes_total"] = 0
        with patch.object(domain, "_read_fixture", return_value=data):
            result = api.get_service_kpis("ES", "2026-08")
        self.assertTrue(all(kpi["value"] == 0 for kpi in result["kpis"]))
        self.assertEqual([kpi["status"] for kpi in result["kpis"]], ["breach", "breach", "pass", "pass", "pass"])
        self.assert_json(result)

    def test_inconsistent_fixture_values_raise_explicit_value_errors(self):
        prefix = ("countries", "ES", "periods", "2026-08")
        counters = (*prefix, "counters")
        cases = (
            ((*counters, "opening_backlog"), -1),
            ((*counters, "incidents_opened"), True),
            ((*counters, "resolution_minutes_total"), 1.5),
            ((*counters, "first_response_minutes_total"), -10),
            ((*counters, "downtime_minutes"), 50000),
            ((*counters, "incidents_resolved"), 121),
            ((*counters, "first_response_count"), 101),
            ((*counters, "sla_by_priority", "P1", "met"), 11),
            ((*counters, "sla_by_priority", "P1", "eligible"), 11),
            ((*counters, "sla_by_priority"), {}),
            ((*counters, "total_service_minutes"), None),
            ((*prefix, "counters"), []),
            ((*prefix, "synthetic"), False),
            ((*prefix, "highlights", 0, "impact_minutes"), 145),
            ((*prefix, "highlights", 0, "priority"), ["P1"]),
            (("countries", "ES", "periods", "2026-09", "counters", "opening_backlog"), 21),
            (("sla_rules", "priority_weights", "P1"), "0"),
            (("sla_rules", "priority_weights", "P1"), "-1"),
            (("sla_rules", "priority_weights", "P1"), "NaN"),
            (("sla_rules", "priority_weights", "P1"), 5),
            (("sla_rules", "rules", "weighted_sla_pct", "target"), "101"),
            (("sla_rules", "rules", "weighted_sla_pct", "target"), "not-a-number"),
            (("sla_rules", "rules", "weighted_sla_pct", "target"), "Infinity"),
            (("sla_rules", "rules", "weighted_sla_pct", "target"), "-Infinity"),
            (("sla_rules", "rules", "weighted_sla_pct", "target"), 95.0),
            (("sla_rules", "rules", "weighted_sla_pct", "operator"), ">"),
            (("sla_rules", "rules", "backlog", "target"), "20.5"),
            (("kpi_glossary", "entries", "availability_pct", "unit"), "hours"),
            (("countries", "FR", "aliases"), ["Spain"]),
            (("schema_version",), True),
            (("synthetic",), False),
        )
        for path, value in cases:
            with self.subTest(path=path, value=value):
                data = deepcopy(self.fixture)
                _replace(data, path, value)
                with patch.object(domain, "_read_fixture", return_value=data):
                    with self.assertRaises(ValueError):
                        api.get_service_kpis("ES", "2026-08")
                    with self.assertRaises(ValueError):
                        api.build_review_pack("ES", "2026-08")

    def test_missing_fixture_fields_are_not_silently_defaulted(self):
        for path in (
            ("countries", "ES", "periods", "2026-08", "counters"),
            ("countries", "ES", "baseline_hours"),
            ("countries", "ES", "delivery_targets"),
            ("sla_rules", "rules", "weighted_sla_pct"),
            ("kpi_glossary",),
            ("report_template",),
        ):
            data = deepcopy(self.fixture)
            cursor = data
            for key in path[:-1]:
                cursor = cursor[key]
            del cursor[path[-1]]
            with self.subTest(path=path), patch.object(domain, "_read_fixture", return_value=data):
                with self.assertRaises(ValueError):
                    api.get_service_kpis("ES", "2026-08")

    def test_template_and_rule_sources_drive_both_pack_and_knowledge(self):
        data = deepcopy(self.fixture)
        data["report_template"]["markdown"] = "Fixture template marker\n\n" + data["report_template"]["markdown"]
        data["sla_rules"]["rules"]["availability_pct"]["target"] = "99"
        data["sla_rules"]["rules"]["availability_pct"]["sustain_action"] = "Rehearse the fictional custom checkpoint."
        with patch.object(domain, "_read_fixture", return_value=data):
            pack = api.build_review_pack("ES", "2026-09")
            docs = api.knowledge_documents()
        self.assertTrue(pack["markdown"].startswith("Fixture template marker"))
        self.assertEqual(_kpis(pack)["availability_pct"]["status"], "pass")
        self.assertIn(">= 99.00 % | PASS", pack["markdown"])
        self.assertIn("Rehearse the fictional custom checkpoint.", pack["markdown"])
        self.assertIn("Fixture template marker", next(doc["content"] for doc in docs if doc["source_path"].endswith("/report-template")))
        self.assertIn(">= 99 %", next(doc["content"] for doc in docs if doc["source_path"].endswith("/sla-rules")))

    def test_invalid_templates_raise_value_error(self):
        invalid = ("# {title}", "{title.__class__}", "{title!r}", "{", "")
        for text in invalid:
            data = deepcopy(self.fixture)
            data["report_template"]["markdown"] = text
            with self.subTest(text=text), patch.object(domain, "_read_fixture", return_value=data):
                with self.assertRaises(ValueError):
                    api.build_review_pack("ES", "2026-09")

    def test_actions_are_concrete_fictional_proposals_derived_from_rules(self):
        for country, month in _EXPECTED:
            pack = api.build_review_pack(country, month)
            self.assertEqual(len(pack["actions"]), 5)
            for action in pack["actions"]:
                kpi = _kpis(pack)[action["kpi_id"]]
                rule = self.fixture["sla_rules"]["rules"][action["kpi_id"]]
                self.assertTrue(action["synthetic"])
                self.assertEqual(action["status"], "proposed_only")
                self.assertEqual(action["kpi_status"], kpi["status"])
                self.assertTrue(action["responsible_role"].startswith("Fictional "))
                self.assertEqual(action["action"], rule["breach_action" if kpi["status"] == "breach" else "sustain_action"])
                self.assertEqual(action["priority"], "corrective" if kpi["status"] == "breach" else "monitor")
                self.assertIn(action["action"], pack["markdown"])
                self.assertIn("synthetic", action["due"])
                self.assertIn("/knowledge/review/sla-rules", action["sources"])

    def test_knowledge_documents_and_every_markdown_evidence_link_resolve(self):
        docs = api.knowledge_documents()
        self.assertEqual(len(docs), 11)
        self.assertEqual(len({doc["id"] for doc in docs}), 11)
        paths = {doc["source_path"] for doc in docs}
        self.assertEqual(len(paths), 11)
        for doc in docs:
            self.assertTrue({"id", "title", "content", "source_path"} <= doc.keys())
            self.assertTrue(doc["synthetic"])
            self.assertIn("SYNTHETIC DEMO DATA - NOT PRODUCTION", doc["content"])
            self.assertTrue(doc["source_path"].startswith("/knowledge/review/"))
            self.assertTrue(doc["content"])
        for country, month in _EXPECTED:
            pack = api.build_review_pack(country, month)
            links = set(re.findall(r"\]\((/knowledge/review/[^)]+)\)", pack["markdown"]))
            self.assertTrue(links <= paths)
            self.assertTrue({"/knowledge/review/report-template", "/knowledge/review/sla-rules", "/knowledge/review/kpi-glossary"} <= links)
            for source in pack["sources"]:
                self.assertIn(source["source_path"], links)
            operational_doc = next(doc for doc in docs if doc["source_path"] == f"/knowledge/review/operations-{country.lower()}-{month}")
            for kpi in pack["kpis"]:
                self.assertIn(f"| {kpi['name']} | {kpi['display_value']} |", operational_doc["content"])
        self.assert_json(docs)

    def test_all_source_paths_match_registered_two_segment_knowledge_routes(self):
        docs = api.knowledge_documents()
        paths = {doc["source_path"] for doc in docs}
        for path in paths:
            self.assertIsNotNone(re.fullmatch(r"/knowledge/[^/]+/[^/]+", path))

        def check(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key.endswith("source_path") and item is not None:
                        self.assertIn(item, paths)
                    elif key == "sources":
                        for source in item:
                            if isinstance(source, str):
                                self.assertIn(source, paths)
                    elif key == "synthetic":
                        self.assertIs(item, True)
                    check(item)
            elif isinstance(value, list):
                for item in value:
                    check(item)
            elif isinstance(value, str):
                for link in re.findall(r"\]\((/knowledge/[^)]+)\)", value):
                    self.assertIn(link, paths)

        check(docs)
        for country, month in _EXPECTED:
            check(api.get_service_kpis(country, month))
            check(api.build_review_pack(country, month))
        for country in ("ES", "BR", "FR"):
            check(api.get_delivery_targets(country))

    def test_nested_or_empty_knowledge_document_segments_are_rejected(self):
        locations = (
            ("sla_rules", "source_path"),
            ("countries", "ES", "periods", "2026-09", "source_path"),
        )
        invalid_paths = (
            "/knowledge/review/operations/es/2026-09",
            "/knowledge/review/operations-es-2026-09/extra",
            "/knowledge/review/",
            "/knowledge/review/operations-es-2026-09/",
            "/knowledge/review//operations-es-2026-09",
        )
        for location in locations:
            for path in invalid_paths:
                data = deepcopy(self.fixture)
                _replace(data, location, path)
                with self.subTest(location=location, path=path):
                    with patch.object(domain, "_read_fixture", return_value=data):
                        for function, arguments in (
                            (api.get_service_kpis, ("ES", "2026-09")),
                            (api.build_review_pack, ("ES", "2026-09")),
                            (api.get_delivery_targets, ("ES",)),
                            (api.knowledge_documents, ()),
                        ):
                            with self.assertRaisesRegex(ValueError, "source_path"):
                                function(*arguments)

    def test_delivery_targets_are_synthetic_example_addresses_and_mock_teams_ids(self):
        for country in ("ES", "BR", "FR"):
            targets = api.get_delivery_targets(country)
            self.assertIsInstance(targets, list)
            self.assertEqual({target["channel"] for target in targets}, {"email", "teams"})
            self.assertEqual(len(targets), 2)
            for target in targets:
                self.assertIs(target["synthetic"], True)
                self.assertTrue(target["display_name"].startswith("Fictional "))
                self.assertIn("NOT PRODUCTION", target["classification"])
                self.assertEqual(target["country"], country)
                self.assertIn("No email or Teams message is sent", target["delivery_note"])
                self.assertEqual(target["source_path"], "/knowledge/review/delivery-targets")
                if target["channel"] == "email":
                    self.assertTrue(target["address"].endswith(".example"))
                else:
                    self.assertTrue(target["target_id"].startswith("mock-teams-"))
            self.assert_json(targets)

    def test_nonmock_delivery_targets_are_rejected_even_without_sending(self):
        cases = (
            (0, "address", "someone@real-company.com"),
            (0, "synthetic", False),
            (1, "target_id", "actual-teams-channel-id"),
            (1, "channel", "webhook"),
        )
        for index, field, value in cases:
            data = deepcopy(self.fixture)
            data["countries"]["ES"]["delivery_targets"][index][field] = value
            with self.subTest(field=field), patch.object(domain, "_read_fixture", return_value=data):
                with self.assertRaises(ValueError):
                    api.get_delivery_targets("ES")

    def test_unknown_baselines_savings_and_roi_are_never_estimated(self):
        for country, month in _EXPECTED:
            for result in (api.get_service_kpis(country, month), api.build_review_pack(country, month)):
                for field in ("baseline_hours", "time_saved_hours", "roi"):
                    self.assertIsNone(result[field])
                self.assertIn("ask owner", result["effort_note"])
                self.assertIn("do not estimate", result["effort_note"])
                self.assertTrue(result["synthetic"])
                self.assertIn("not production", result["disclaimer"])
                if "markdown" in result:
                    self.assertIn("Baseline hours per country: unknown (ask owner)", result["markdown"])
                    self.assertIn("Time saved: unknown (ask owner)", result["markdown"])
                    self.assertIn("ROI: unknown", result["markdown"])
                    self.assertNotRegex(result["markdown"], r"\b[0-9]+(?:\.[0-9]+)?\s+(?:hours?|EUR|USD|BRL)\b")
        for field in ("baseline_hours", "time_saved_hours", "roi"):
            data = deepcopy(self.fixture)
            data["countries"]["ES"][field] = 0
            with self.subTest(field=field), patch.object(domain, "_read_fixture", return_value=data):
                with self.assertRaisesRegex(ValueError, "must remain unknown"):
                    api.build_review_pack("ES", "2026-09")

    def test_outputs_are_repeatable_and_independent_of_the_decimal_context(self):
        expected = api.build_review_pack("FR", "2026-09")
        docs = api.knowledge_documents()
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_DOWN
            context.traps[Inexact] = True
            context.traps[Rounded] = True
            self.assertEqual(api.build_review_pack("FR", "2026-09"), expected)
            self.assertEqual(api.knowledge_documents(), docs)
        self.assertEqual(api.build_review_pack("FR", "2026-09"), expected)

    def test_outputs_do_not_mutate_fixture_or_share_caller_mutable_state(self):
        data = deepcopy(self.fixture)
        unchanged = deepcopy(data)
        with patch.object(domain, "_read_fixture", return_value=data):
            expected = api.build_review_pack("ES", "2026-09")
            changed = api.build_review_pack("ES", "2026-09")
            changed["kpis"][0]["target"]["value"] = 0
            changed["raw_counters"]["sla_by_priority"]["P1"]["met"] = 0
            changed["highlights"][0]["summary"] = "changed by caller"
            changed["actions"][0]["action"] = "changed by caller"
            targets = api.get_delivery_targets("ES")
            targets[0]["address"] = "changed@example.invalid"
            documents = api.knowledge_documents()
            documents[0]["content"] = "changed by caller"
            self.assertEqual(api.build_review_pack("ES", "2026-09"), expected)
            self.assertEqual(data, unchanged)
            self.assertTrue(api.get_delivery_targets("ES")[0]["address"].endswith(".example"))
            self.assertNotEqual(api.knowledge_documents()[0]["content"], "changed by caller")

    def test_each_api_reads_a_single_fixture_snapshot(self):
        for function, arguments in (
            (api.get_service_kpis, ("ES", "2026-09")),
            (api.build_review_pack, ("ES", "2026-09")),
            (api.get_delivery_targets, ("ES",)),
            (api.knowledge_documents, ()),
        ):
            with self.subTest(function=function.__name__):
                with patch.object(domain, "_read_fixture", return_value=deepcopy(self.fixture)) as read:
                    function(*arguments)
                    read.assert_called_once_with()

    def test_missing_unreadable_or_malformed_fixture_is_an_explicit_error(self):
        for error in (FileNotFoundError("missing"), PermissionError("denied"), UnicodeError("encoding")):
            with patch.object(domain, "_FIXTURE_PATH") as path:
                path.read_text.side_effect = error
                with self.assertRaisesRegex(ValueError, "cannot read the service-review fixture"):
                    api.knowledge_documents()
        with patch.object(domain, "_FIXTURE_PATH") as path:
            path.read_text.return_value = "{not valid json"
            with self.assertRaisesRegex(ValueError, "cannot read the service-review fixture"):
                api.get_service_kpis("ES", "2026-08")


if __name__ == "__main__":
    unittest.main()
