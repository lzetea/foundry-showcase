"""Woodgrove fund data & RFP workspace API (synthetic "system of record").

A plain REST API with an OpenAPI contract. It deliberately contains no MCP
code: Azure API Management exposes selected operations as an MCP server, which
is the pattern for reusing existing enterprise APIs as governed agent tools.

The backend trusts only the gateway: every business route requires the
``x-woodgrove-backend-key`` header, which APIM injects from a named value.
"""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Path as PathParam, Query
from pydantic import BaseModel, Field

from funddata import perf, store

from .drafts import DraftNotFoundError, DraftStore

LOGGER = logging.getLogger("woodgrove.fund_api")
SERVICE_NAME = "woodgrove-fund-data-api"


def _configure_telemetry(app: FastAPI) -> None:
    if not os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        return
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        os.environ.setdefault("OTEL_SERVICE_NAME", SERVICE_NAME)
        configure_azure_monitor()
        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz")
    except Exception:  # telemetry must never take the API down
        LOGGER.exception("Azure Monitor telemetry could not be configured")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_path = Path(os.environ.get("WOODGROVE_DRAFTS_DB", Path.cwd() / ".local" / "woodgrove-drafts.sqlite3"))
    app.state.drafts = DraftStore(db_path)
    yield


app = FastAPI(
    title="Woodgrove Fund Data & RFP Workspace API",
    version="1.0.0",
    description=(
        "Synthetic system of record for the Woodgrove RFP/DDQ demo: fund reference data, "
        "performance, fees, holdings, investment team, and an RFP draft workspace. "
        "All data is fictional."
    ),
    lifespan=lifespan,
)
_configure_telemetry(app)


def require_gateway(x_woodgrove_backend_key: Annotated[str | None, Header(include_in_schema=False)] = None) -> None:
    expected = os.environ.get("WOODGROVE_BACKEND_KEY", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Backend key is not configured.")
    if not x_woodgrove_backend_key or not secrets.compare_digest(x_woodgrove_backend_key, expected):
        raise HTTPException(status_code=401, detail="Requests must come through the API gateway.")


FundId = Annotated[str, PathParam(description="Fund identifier, for example HGE, LCP or SLG.")]


def _fund_or_404(fund_id: str) -> dict:
    try:
        return store.fund(fund_id)
    except store.UnknownFundError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    return {"status": "ok", "service": SERVICE_NAME}


@app.get(
    "/firm",
    operation_id="get_firm_overview",
    summary="Get Woodgrove Asset Management firm facts",
    description="Firm-level facts for RFP/DDQ answers: AUM, headcount, ownership, registrations and affiliates, as of the data date.",
    dependencies=[Depends(require_gateway)],
)
def get_firm_overview() -> dict:
    return {"as_of": store.as_of(), **store.firm()}


@app.get(
    "/funds",
    operation_id="list_funds",
    summary="List funds available for RFP/DDQ responses",
    description="Returns fund id, name, affiliate, asset class, benchmark, inception date and AUM for every fund.",
    dependencies=[Depends(require_gateway)],
)
def list_funds() -> dict:
    keys = ("fund_id", "name", "affiliate", "asset_class", "benchmark", "inception_date", "fund_aum_usd_mm", "strategy_aum_usd_mm")
    return {"as_of": store.as_of(), "funds": [{k: f[k] for k in keys} for f in store.funds()]}


@app.get(
    "/funds/{fund_id}",
    operation_id="get_fund_profile",
    summary="Get a fund profile",
    description="Strategy, objective, benchmark, vehicles, AUM, holdings count, active share, turnover and portfolio guidelines for one fund.",
    dependencies=[Depends(require_gateway)],
)
def get_fund_profile(fund_id: FundId) -> dict:
    fund = _fund_or_404(fund_id)
    excluded = {"share_classes", "separate_account_fee_schedule", "team", "top_holdings", "sector_weights_pct", "region_weights_pct"}
    return {"as_of": store.as_of(), **{k: v for k, v in fund.items() if k not in excluded}}


@app.get(
    "/funds/{fund_id}/performance",
    operation_id="get_fund_performance",
    summary="Get trailing gross and net performance versus benchmark",
    description=(
        "Trailing 1, 3, 5, 10-year and since-inception returns, gross and net of fees, with benchmark "
        "and excess returns. Periods longer than one year are annualized. Always report net and gross together."
    ),
    dependencies=[Depends(require_gateway)],
)
def get_fund_performance(fund_id: FundId) -> dict:
    _fund_or_404(fund_id)
    return perf.trailing_returns(fund_id)


@app.get(
    "/funds/{fund_id}/calendar-returns",
    operation_id="get_calendar_year_returns",
    summary="Get calendar-year returns",
    description="Calendar-year gross, net and benchmark returns since inception; partial years are flagged.",
    dependencies=[Depends(require_gateway)],
)
def get_calendar_year_returns(fund_id: FundId) -> dict:
    _fund_or_404(fund_id)
    return perf.calendar_year_returns(fund_id)


def _blended_fee(schedule: dict, mandate_usd_mm: float) -> dict:
    remaining, fee_usd_mm, breakdown = mandate_usd_mm, 0.0, []
    for tier in schedule["tiers"]:
        upper = tier["to_usd_mm"]
        size = remaining if upper is None else min(remaining, upper - tier["from_usd_mm"])
        if size <= 0:
            break
        fee_usd_mm += size * tier["fee_pct"] / 100
        breakdown.append({"assets_usd_mm": round(size, 2), "fee_pct": tier["fee_pct"]})
        remaining -= size
    return {
        "mandate_usd_mm": mandate_usd_mm,
        "meets_minimum": mandate_usd_mm >= schedule["minimum_account_usd_mm"],
        "annual_fee_usd": round(fee_usd_mm * 1_000_000, 0),
        "effective_fee_pct": round(fee_usd_mm / mandate_usd_mm * 100, 4),
        "tier_breakdown": breakdown,
    }


@app.get(
    "/funds/{fund_id}/fees",
    operation_id="get_fund_fees",
    summary="Get share-class fees and the separate-account fee schedule",
    description=(
        "Management fees and net expense ratios by share class, plus the tiered separate-account schedule. "
        "Pass mandate_usd_mm to compute the effective annual fee for a separate-account mandate of that size."
    ),
    dependencies=[Depends(require_gateway)],
)
def get_fund_fees(
    fund_id: FundId,
    mandate_usd_mm: Annotated[float | None, Query(gt=0, description="Separate-account mandate size in USD millions.")] = None,
) -> dict:
    fund = _fund_or_404(fund_id)
    result = {
        "fund_id": fund["fund_id"],
        "fund_name": fund["name"],
        "as_of": store.as_of(),
        "share_classes": fund["share_classes"],
        "separate_account_fee_schedule": fund["separate_account_fee_schedule"],
    }
    if mandate_usd_mm is not None:
        result["mandate_fee"] = _blended_fee(fund["separate_account_fee_schedule"], mandate_usd_mm)
    return result


@app.get(
    "/funds/{fund_id}/holdings",
    operation_id="get_holdings_summary",
    summary="Get top holdings and sector/region weights",
    description="Top ten holdings and sector and region weights as of the data date.",
    dependencies=[Depends(require_gateway)],
)
def get_holdings_summary(fund_id: FundId) -> dict:
    fund = _fund_or_404(fund_id)
    return {
        "fund_id": fund["fund_id"],
        "fund_name": fund["name"],
        "as_of": store.as_of(),
        "number_of_holdings": fund["number_of_holdings"],
        "top_holdings": fund["top_holdings"],
        "sector_weights_pct": fund["sector_weights_pct"],
        "region_weights_pct": fund["region_weights_pct"],
    }


@app.get(
    "/funds/{fund_id}/team",
    operation_id="get_investment_team",
    summary="Get the investment team and recent personnel changes",
    description="Portfolio managers with experience and tenure, analyst headcount, and personnel changes in the last three years.",
    dependencies=[Depends(require_gateway)],
)
def get_investment_team(fund_id: FundId) -> dict:
    fund = _fund_or_404(fund_id)
    return {"fund_id": fund["fund_id"], "fund_name": fund["name"], "as_of": store.as_of(), **fund["team"]}


class DraftSection(BaseModel):
    question: str = Field(description="The consultant's DDQ question.")
    answer: str = Field(description="The drafted answer text.")
    sources: list[str] = Field(default_factory=list, description="Citations: document titles/URLs or system names used.")


class ComplianceReview(BaseModel):
    status: str = Field(description="Compliance review outcome, for example 'approved', 'approved_with_edits' or 'needs_changes'.")
    reviewer: str = Field(default="woodgrove-compliance-reviewer", description="Who or what performed the review.")
    notes: str = Field(default="", description="Required disclosures or edits applied.")


class RfpDraftRequest(BaseModel):
    consultant: str = Field(description="Consultant or prospect that issued the RFP/DDQ.")
    fund_id: str = Field(description="Fund identifier, for example HGE.")
    title: str = Field(description="Short title for the draft.")
    sections: list[DraftSection] = Field(min_length=1, description="Drafted question/answer sections.")
    compliance_review: ComplianceReview | None = Field(default=None, description="Result of the compliance review, if performed.")
    idempotency_key: str | None = Field(default=None, description="Optional key; retries with the same key return the same draft.")


@app.post(
    "/rfp-drafts",
    operation_id="save_rfp_draft",
    summary="Save an RFP/DDQ draft to the RFP workspace (write)",
    description=(
        "Persists drafted DDQ answers as a new draft in the synthetic RFP workspace and returns its draft id. "
        "This is a write operation and requires human approval. Nothing is sent to the consultant."
    ),
    dependencies=[Depends(require_gateway)],
    status_code=201,
)
def save_rfp_draft(request: RfpDraftRequest) -> dict:
    try:
        store.normalize_fund_id(request.fund_id)
    except store.UnknownFundError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
    payload = request.model_dump(exclude={"idempotency_key"})
    payload["fund_id"] = store.normalize_fund_id(request.fund_id)
    record, created = app.state.drafts.save(payload, request.idempotency_key)
    return {**record, "created": created}


@app.get(
    "/rfp-drafts/{draft_id}",
    operation_id="get_rfp_draft",
    summary="Get a saved RFP/DDQ draft",
    description="Returns a saved draft by its id, for example DDQ-DRAFT-0001.",
    dependencies=[Depends(require_gateway)],
)
def get_rfp_draft(draft_id: Annotated[str, PathParam(description="Draft id, for example DDQ-DRAFT-0001.")]) -> dict:
    try:
        return app.state.drafts.get(draft_id)
    except DraftNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Draft '{draft_id}' not found.") from exc


@app.get(
    "/rfp-drafts",
    operation_id="list_rfp_drafts",
    summary="List recent RFP/DDQ drafts",
    description="Most recent drafts first.",
    dependencies=[Depends(require_gateway)],
)
def list_rfp_drafts(limit: Annotated[int, Query(ge=1, le=50)] = 10) -> dict:
    return {"drafts": app.state.drafts.recent(limit)}
