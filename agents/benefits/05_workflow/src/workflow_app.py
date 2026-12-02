"""Scenario 05 - Contoso Benefits regulatory change desk, as a MAF workflow graph.

Unlike scenario 03 (agents-as-tools, orchestration decided by an LLM), the
topology here is declared in code with ``WorkflowBuilder``:

    intake  ->  rules / exposure / precedent  (fan-out, run concurrently)
            ->  assessor                      (fan-in, deterministic severity)
            ->  approval gate                 (pauses via ctx.request_info)
            ->  escalation writer | watch-note writer   (switch-case)

Every node emits its own ``executor.process`` span and every hop emits
``edge_group.process``, so the run can be walked step by step in the Foundry
portal - and streamed live to the UI in server.py.
"""

# No `from __future__ import annotations` here: MAF resolves the @handler and
# @response_handler signatures at decoration time and rejects string annotations.

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
from agent_framework import (
    Case,
    Default,
    Executor,
    Workflow,
    WorkflowBuilder,
    WorkflowContext,
    executor,
    handler,
    response_handler,
)
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

MODEL_DEPLOYMENT = os.getenv(
    "MODEL_DEPLOYMENT_NAME",
    os.getenv("AZURE_AI_MODEL_DEPLOYMENT_NAME", "gpt-5.4-nano"),
)
WORKFLOW_IDENTIFIER = os.getenv("AGENT_NAME", "contoso-desk-workflow")

PROJECT_ENDPOINT = os.getenv("AZURE_AI_PROJECT_ENDPOINT", "").strip().rstrip("/")
FOUNDRY_SCOPE = "https://ai.azure.com/.default"
# Hosted agents cold-start on first call; the fan-out waits on the slowest one.
AGENT_TIMEOUT_SECONDS = float(os.getenv("HOSTED_AGENT_TIMEOUT", "180"))

_HERE = Path(__file__).resolve().parent
# Staged into the image at build time; falls back to the repo copy for local runs.
DATA_DIR = _HERE / "data"
if not DATA_DIR.exists():
    DATA_DIR = _HERE.parents[3] / "data" / "contoso-benefits"


def _load(name: str) -> pd.DataFrame:
    df = pd.read_csv(DATA_DIR / name)
    if "country_code" in df.columns:
        df["country_code"] = df["country_code"].astype(str).str.upper()
    return df


signals_df = _load("signals.csv")
regulations_df = _load("regulations.csv")
exposure_df = _load("exposure.csv")
precedents_df = _load("precedents.csv")


# ---------------------------------------------------------------------------
# Messages passed along the edges
# ---------------------------------------------------------------------------


@dataclass
class RegulatorySignal:
    signal_id: str
    country_code: str
    country: str
    topic: str
    headline: str
    source: str
    published_on: str
    signal_type: str

    def brief(self) -> str:
        return (
            f"Signal {self.signal_id} ({self.signal_type}) in {self.country} "
            f"[{self.country_code}], topic '{self.topic}', published {self.published_on}.\n"
            f"Headline: {self.headline}\nSource: {self.source}"
        )


@dataclass
class Finding:
    author: str
    text: str
    signal: RegulatorySignal
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass
class Assessment:
    signal: RegulatorySignal
    findings: list[Finding]
    severity: str
    score: int
    rationale: list[str]
    decision: str = "pending"
    decision_note: str = ""

    def dossier(self) -> str:
        parts = [self.signal.brief(), f"\nComputed severity: {self.severity} (score {self.score})"]
        parts += [f"- {reason}" for reason in self.rationale]
        for finding in self.findings:
            parts.append(f"\n## {finding.author}\n{finding.text}")
        if self.decision != "pending":
            note = self.decision_note or "(no note)"
            parts.append(f"\n## Compliance lead decision\n{self.decision}: {note}")
        return "\n".join(parts)


@dataclass
class ApprovalRequest:
    """Payload surfaced to the human. Carries the assessment so the gate stays stateless."""

    assessment: Assessment


@dataclass
class ApprovalDecision:
    decision: str
    note: str = ""


# ---------------------------------------------------------------------------
# Hosted agents - each analyst and writer is its own Foundry asset
# ---------------------------------------------------------------------------

RULES_ANALYST = "contoso-desk-rules-analyst"
EXPOSURE_ANALYST = "contoso-desk-exposure-analyst"
PRECEDENT_ANALYST = "contoso-desk-precedent-analyst"
ESCALATION_WRITER = "contoso-desk-escalation-writer"
WATCH_NOTE_WRITER = "contoso-desk-watch-note-writer"

_token_provider = None


def _bearer() -> str:
    global _token_provider
    if _token_provider is None:
        _token_provider = get_bearer_token_provider(DefaultAzureCredential(), FOUNDRY_SCOPE)
    return _token_provider()


class HostedAgent:
    """Calls one Foundry hosted agent over its own Responses endpoint.

    Each agent is a separate deployable with its own image and its own Entra
    identity, so this is a network hop, not an in-process call. Failures are
    returned as text rather than raised: one analyst being down should degrade
    the dossier, not abort the run.
    """

    def __init__(self, agent_name: str) -> None:
        self.name = agent_name
        if not PROJECT_ENDPOINT:
            raise RuntimeError(
                "AZURE_AI_PROJECT_ENDPOINT must be set so the workflow can reach "
                "the hosted agents."
            )
        self._base_url = f"{PROJECT_ENDPOINT}/agents/{agent_name}/endpoint/protocols/openai"

    async def run(self, prompt: str) -> str:
        client = AsyncOpenAI(
            base_url=self._base_url,
            api_key="placeholder",  # the Authorization header is what authenticates
            default_query={"api-version": "v1"},
            default_headers={"Authorization": f"Bearer {_bearer()}"},
            timeout=AGENT_TIMEOUT_SECONDS,
        )
        try:
            response = await client.responses.create(
                model=self.name,
                input=prompt,
                extra_body={"store": False},
            )
            return (response.output_text or "").strip()
        except Exception as exc:  # noqa: BLE001 - surface it in the dossier
            logger.exception("Hosted agent %s failed", self.name)
            return f"[{self.name} unavailable: {str(exc)[:200]}]"
        finally:
            await client.close()


# ---------------------------------------------------------------------------
# Executors
# ---------------------------------------------------------------------------


def resolve_signal(query: str) -> RegulatorySignal:
    """Match free text to a row in signals.csv by signal id, country code or country name."""
    needle = (query or "").strip()
    if not needle:
        raise ValueError("Empty query: pass a signal id, country code or country name.")

    lowered = needle.lower()
    for column in ("signal_id", "country_code", "country"):
        hit = signals_df[signals_df[column].astype(str).str.lower() == lowered]
        if not hit.empty:
            return RegulatorySignal(**hit.iloc[0].to_dict())

    contains = signals_df[
        signals_df["country"].str.contains(needle, case=False, na=False)
        | signals_df["headline"].str.contains(needle, case=False, na=False)
        | signals_df["topic"].str.contains(needle, case=False, na=False)
    ]
    if not contains.empty:
        return RegulatorySignal(**contains.iloc[0].to_dict())

    known = ", ".join(f"{r.country_code} ({r.country})" for r in signals_df.itertuples())
    raise ValueError(f"No signal matched {needle!r}. Tracked markets: {known}.")


@executor(id="intake")
async def intake(query: str, ctx: WorkflowContext[RegulatorySignal]) -> None:
    await ctx.send_message(resolve_signal(query))


class AnalystExecutor(Executor):
    """Calls one hosted analyst agent over the signal and emits a typed Finding."""

    def __init__(self, executor_id: str, agent_name: str, metrics_for: str | None = None) -> None:
        super().__init__(id=executor_id)
        self._agent = HostedAgent(agent_name)
        self._metrics_for = metrics_for

    @handler
    async def analyse(self, signal: RegulatorySignal, ctx: WorkflowContext[Finding]) -> None:
        text = await self._agent.run(signal.brief())
        await ctx.send_message(
            Finding(
                author=self._agent.name,
                text=text,
                signal=signal,
                metrics=_metrics(self._metrics_for, signal),
            )
        )


def _metrics(kind: str | None, signal: RegulatorySignal) -> dict[str, Any]:
    """Structured figures for the assessor, read straight from the CSVs.

    The assessor scores on these rather than on the agents' prose, so severity
    stays deterministic and reproducible across runs.
    """
    if kind == "exposure":
        rows = exposure_df[exposure_df["country_code"] == signal.country_code]
        if rows.empty:
            return {}
        row = rows.iloc[0]
        return {
            "benefit_volume_eur_m": float(row["benefit_volume_eur_m"]),
            "float_balance_eur_m": float(row["float_balance_eur_m"]),
            "float_revenue_eur_m": float(row["float_revenue_eur_m"]),
            "float_share_pct": float(row["float_share_of_country_revenue_pct"]),
            "merchants": int(row["merchants"]),
            "employer_clients": int(row["employer_clients"]),
        }
    if kind == "precedent":
        rows = precedents_df[precedents_df["country_code"] == signal.country_code]
        topical = rows[rows["topic"] == signal.topic]
        if not topical.empty:
            rows = topical
        if rows.empty:
            return {}
        return {"volume_impact_pct": float(rows.iloc[0]["volume_impact_pct"])}
    return {}


_BINDING = {"enacted", "binding-opinion"}
_PROPOSED = {"draft-decree"}


def score_signal(signal: RegulatorySignal, metrics: dict) -> tuple[str, int, list[str]]:
    """Score a signal from the CSV figures, not the analysts' prose.

    Keeping this deterministic is the point of the assessor node: the same
    signal always scores the same way, so two runs are comparable in a trace.
    """
    float_share = metrics.get("float_share_pct", 0.0)
    float_balance = metrics.get("float_balance_eur_m", 0.0)
    impact = metrics.get("volume_impact_pct", 0.0)

    score = 0
    rationale: list[str] = []

    if float_share >= 45:
        score += 2
        rationale.append(f"Float funds {float_share:.0f}% of country revenue (>=45%).")
    elif float_share >= 35:
        score += 1
        rationale.append(f"Float funds {float_share:.0f}% of country revenue (>=35%).")

    if float_balance >= 50:
        score += 2
        rationale.append(f"Float balance EUR {float_balance:.0f}m is above the EUR 50m bar.")
    elif float_balance >= 20:
        score += 1
        rationale.append(f"Float balance EUR {float_balance:.0f}m is above the EUR 20m bar.")

    if signal.signal_type in _BINDING:
        score += 2
        rationale.append(f"Signal is already binding ({signal.signal_type}).")
    elif signal.signal_type in _PROPOSED:
        score += 1
        rationale.append(f"Signal is a formal proposal ({signal.signal_type}).")

    if impact <= -10:
        score += 1
        rationale.append(f"Closest precedent cost {impact:.0f}% of volume.")

    severity = "High" if score >= 5 else "Medium" if score >= 3 else "Low"
    if not rationale:
        rationale.append("No exposure or bindingness thresholds were crossed.")

    return severity, score, rationale


@executor(id="assessor")
async def assessor(findings: list[Finding], ctx: WorkflowContext[Assessment]) -> None:
    merged: dict[str, Any] = {}
    for finding in findings:
        merged.update(finding.metrics)

    signal = findings[0].signal
    severity, score, rationale = score_signal(signal, merged)

    await ctx.send_message(
        Assessment(
            signal=signal,
            findings=findings,
            severity=severity,
            score=score,
            rationale=rationale,
        )
    )


class ApprovalGate(Executor):
    """Pauses the run and hands the assessment to a compliance lead."""

    def __init__(self) -> None:
        super().__init__(id="approval_gate")

    @handler
    async def request_approval(
        self, assessment: Assessment, ctx: WorkflowContext[Assessment]
    ) -> None:
        await ctx.request_info(
            request_data=ApprovalRequest(assessment=assessment),
            response_type=ApprovalDecision,
        )

    @response_handler
    async def apply_decision(
        self,
        original_request: ApprovalRequest,
        response: ApprovalDecision,
        ctx: WorkflowContext[Assessment],
    ) -> None:
        assessment = original_request.assessment
        assessment.decision = response.decision
        assessment.decision_note = response.note
        await ctx.send_message(assessment)


class WriterExecutor(Executor):
    """Terminal node: the hosted writer for whichever branch the gate routed to."""

    def __init__(self, executor_id: str, agent_name: str) -> None:
        super().__init__(id=executor_id)
        self._agent = HostedAgent(agent_name)

    @handler
    async def write(self, assessment: Assessment, ctx: WorkflowContext[None, str]) -> None:
        await ctx.yield_output(await self._agent.run(assessment.dossier()))


def _should_escalate(assessment: Assessment) -> bool:
    return assessment.severity == "High" and assessment.decision == "approve"


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------


def build_workflow(*, auto_approve: bool = False) -> Workflow:
    """Build the regulatory-change-desk graph.

    The five agent nodes are Foundry hosted agents, each its own image and its
    own Entra identity; this process only owns the topology, the deterministic
    scoring and the human gate.

    ``auto_approve`` swaps the human gate for a pass-through so the workflow can
    be driven by the Responses shim, which cannot pause mid-request.
    """
    rules_node = AnalystExecutor("rules_analyst", RULES_ANALYST)
    exposure_node = AnalystExecutor("exposure_analyst", EXPOSURE_ANALYST, metrics_for="exposure")
    precedent_node = AnalystExecutor("precedent_analyst", PRECEDENT_ANALYST, metrics_for="precedent")
    escalation_node = WriterExecutor("escalation_writer", ESCALATION_WRITER)
    brief_node = WriterExecutor("brief_writer", WATCH_NOTE_WRITER)

    gate: Executor = AutoApprovalGate() if auto_approve else ApprovalGate()

    return (
        WorkflowBuilder(
            start_executor=intake,
            name=WORKFLOW_IDENTIFIER,
            description="Contoso Benefits regulatory change desk (demo, synthetic data)",
            output_executors=[escalation_node, brief_node],
        )
        .add_fan_out_edges(intake, [rules_node, exposure_node, precedent_node])
        .add_fan_in_edges([rules_node, exposure_node, precedent_node], assessor)
        .add_edge(assessor, gate)
        .add_switch_case_edge_group(
            gate,
            [
                Case(condition=_should_escalate, target=escalation_node),
                Default(target=brief_node),
            ],
        )
        .build()
    )


class AutoApprovalGate(Executor):
    """Stand-in for the human gate used by the Responses shim."""

    def __init__(self) -> None:
        super().__init__(id="approval_gate")

    @handler
    async def approve(self, assessment: Assessment, ctx: WorkflowContext[Assessment]) -> None:
        assessment.decision = "approve"
        assessment.decision_note = "auto-approved (non-interactive invocation)"
        await ctx.send_message(assessment)
