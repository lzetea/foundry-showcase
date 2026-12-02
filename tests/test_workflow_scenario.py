"""Unit tests for the scenario 05 workflow's deterministic parts.

Covers signal resolution, the metrics the assessor scores on, and the severity
scoring itself - the pieces that must not vary between runs. The analyst tools
now live inside the hosted agent images, so they are not exercised here.
No Azure, no network, no model calls. Expected values are derived from the
loaded dataframes so the tests stay robust if the sample CSVs are edited.
"""

import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

SRC_DIR = Path(__file__).resolve().parents[1] / "agents" / "benefits" / "05_workflow" / "src"
sys.path.insert(0, str(SRC_DIR))

import server  # noqa: E402
from workflow_app import (  # noqa: E402
    _metrics,
    exposure_df,
    precedents_df,
    resolve_signal,
    score_signal,
    signals_df,
)


def _score(country_code: str, *, float_share, float_balance, impact):
    return score_signal(
        resolve_signal(country_code),
        {
            "float_share_pct": float_share,
            "float_balance_eur_m": float_balance,
            "volume_impact_pct": impact,
        },
    )


# ---------------------------------------------------------------------------
# resolve_signal
# ---------------------------------------------------------------------------
def test_resolve_signal_by_country_code():
    assert resolve_signal("br").country_code == "BR"


def test_resolve_signal_by_country_name():
    assert resolve_signal("Brazil").country_code == "BR"


def test_resolve_signal_by_signal_id():
    signal_id = str(signals_df.iloc[0]["signal_id"])
    assert resolve_signal(signal_id).signal_id == signal_id


def test_resolve_signal_unknown_lists_tracked_markets():
    with pytest.raises(ValueError, match="Tracked markets"):
        resolve_signal("Atlantis")


# ---------------------------------------------------------------------------
# metrics the assessor scores on
# ---------------------------------------------------------------------------
def test_exposure_metrics_match_the_dataframe():
    signal = resolve_signal("BR")
    expected = exposure_df[exposure_df["country_code"] == "BR"].iloc[0]
    metrics = _metrics("exposure", signal)
    assert metrics["float_balance_eur_m"] == expected["float_balance_eur_m"]
    assert metrics["float_share_pct"] == expected["float_share_of_country_revenue_pct"]


def test_precedent_metrics_prefer_the_matching_topic():
    signal = resolve_signal("BR")
    topical = precedents_df[
        (precedents_df["country_code"] == "BR") & (precedents_df["topic"] == signal.topic)
    ]
    assert _metrics("precedent", signal)["volume_impact_pct"] == topical.iloc[0]["volume_impact_pct"]


def test_metrics_are_empty_for_an_unclassified_node():
    assert _metrics(None, resolve_signal("BR")) == {}


# ---------------------------------------------------------------------------
# severity scoring
# ---------------------------------------------------------------------------
def test_high_severity_when_float_is_material_and_precedent_was_costly():
    severity, score, rationale = _score("BR", float_share=62, float_balance=148, impact=-12)
    assert severity == "High"
    assert score >= 5
    assert len(rationale) == 3


def test_low_severity_when_no_threshold_is_crossed():
    severity, score, rationale = _score("CZ", float_share=26, float_balance=8, impact=-9)
    assert severity == "Low"
    assert score == 0
    assert rationale == ["No exposure or bindingness thresholds were crossed."]


def test_enacted_signal_scores_higher_than_a_consultation():
    _, enacted, _ = _score("RO", float_share=47, float_balance=21, impact=6)
    _, consultation, _ = _score("IT", float_share=47, float_balance=21, impact=6)
    assert enacted == consultation + 2


def test_france_published_decree_is_the_high_severity_demo_story():
    # The headline story: the decree is published, so it must reach the
    # approval gate and the escalation memo, scored from the real dataset.
    signal = resolve_signal("FR")
    assert signal.signal_type == "enacted"
    assert "daily cap" in signal.headline and "paper" in signal.headline
    metrics = {**_metrics("exposure", signal), **_metrics("precedent", signal)}
    severity, score, rationale = score_signal(signal, metrics)
    assert (severity, score) == ("High", 5)
    assert any("already binding" in reason for reason in rationale)


def test_missing_metrics_score_as_low():
    severity, score, _ = score_signal(resolve_signal("BR"), {})
    assert (severity, score) == ("Low", 0)


# ---------------------------------------------------------------------------
# Knowledge documents - what the citation links resolve to
# ---------------------------------------------------------------------------


def test_every_knowledge_document_is_listed_with_a_title():
    docs = asyncio.run(server.list_documents())
    assert docs, "the knowledge corpus should be discoverable"
    assert all(title and title != doc_id for doc_id, title in docs.items())


def test_a_cited_document_renders_with_section_anchors():
    body = asyncio.run(server.get_document("scheme-brazil-pat")).body.decode("utf-8")
    assert '<h2 id="binding-obligations">' in body
    assert "Programa de Alimentacao do Trabalhador" in body


@pytest.mark.parametrize("doc_id", ["../signals", "..", "signals", "does-not-exist"])
def test_document_ids_outside_the_corpus_are_rejected(doc_id):
    with pytest.raises(HTTPException) as err:
        asyncio.run(server.get_document(doc_id))
    assert err.value.status_code == 404
