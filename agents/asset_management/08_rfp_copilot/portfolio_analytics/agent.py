"""LangChain portfolio-analytics agent (runs outside Foundry, called over A2A).

Tools are deterministic wrappers around :mod:`funddata`; the model only decides
which calculations to run and how to present them.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from langchain_core.tools import tool

from funddata import perf, risk, store

LOGGER = logging.getLogger("woodgrove.portfolio_analytics")
AGENT_ID = os.environ.get("WOODGROVE_ANALYTICS_AGENT_ID", "woodgrove-analytics")
MODEL_DEPLOYMENT = os.environ.get("MODEL_DEPLOYMENT_NAME", "gpt-5.4-mini")
INSTRUCTIONS = (Path(__file__).resolve().parent / "instructions.md").read_text(encoding="utf-8")


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _error(exc: Exception) -> str:
    return _json({"error": str(exc.args[0] if exc.args else exc)})


@tool
def list_funds() -> str:
    """List the Woodgrove funds that analytics can be computed for (id, name, benchmark, inception)."""
    return _json(
        {
            "as_of": store.as_of(),
            "funds": [
                {k: f[k] for k in ("fund_id", "name", "benchmark", "inception_date")} for f in store.funds()
            ],
        }
    )


@tool
def compute_risk_metrics(fund_id: str, years: int = 3, basis: str = "net") -> str:
    """Compute trailing risk statistics for a fund versus its benchmark.

    Returns annualized return, volatility, Sharpe ratio, tracking error, information
    ratio, beta, maximum drawdown and up/down capture over the trailing window.

    Args:
        fund_id: Fund identifier, for example HGE, LCP or SLG.
        years: Trailing window in whole years (1, 3, 5 or 10).
        basis: "net" (net of fees, default) or "gross".
    """
    try:
        return _json(risk.risk_metrics(fund_id, years=years, basis=basis))
    except (store.UnknownFundError, ValueError) as exc:
        return _error(exc)


@tool
def compute_trailing_returns(fund_id: str) -> str:
    """Trailing 1/3/5/10-year and since-inception returns, gross and net, versus benchmark."""
    try:
        return _json(perf.trailing_returns(fund_id))
    except store.UnknownFundError as exc:
        return _error(exc)


@tool
def compute_calendar_year_returns(fund_id: str) -> str:
    """Calendar-year gross, net and benchmark returns since inception (partial years flagged)."""
    try:
        return _json(perf.calendar_year_returns(fund_id))
    except store.UnknownFundError as exc:
        return _error(exc)


TOOLS = [list_funds, compute_risk_metrics, compute_trailing_returns, compute_calendar_year_returns]


def build_model():
    """Chat model routed through the APIM AI gateway when configured, else Entra ID direct."""
    from langchain.chat_models import init_chat_model

    endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip().rstrip("/")
    if endpoint.endswith("/openai"):
        endpoint = endpoint[: -len("/openai")]
    api_key = os.environ.get("AZURE_OPENAI_API_KEY", "").strip()
    api_version = os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21")
    if not endpoint:
        raise RuntimeError("AZURE_OPENAI_ENDPOINT is not set.")
    if api_key:
        return init_chat_model(
            f"azure_openai:{MODEL_DEPLOYMENT}",
            azure_endpoint=endpoint,
            api_key=api_key,
            api_version=api_version,
            default_headers={"Ocp-Apim-Subscription-Key": api_key},
        )
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider

    token_provider = get_bearer_token_provider(DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default")
    return init_chat_model(
        f"azure_openai:{MODEL_DEPLOYMENT}",
        azure_endpoint=endpoint,
        azure_ad_token_provider=token_provider,
        api_version=api_version,
    )


def build_agent(model=None):
    from langchain.agents import create_agent

    return create_agent(model=model or build_model(), tools=TOOLS, system_prompt=INSTRUCTIONS, name=AGENT_ID)


def build_tracer():
    """OpenTelemetry GenAI tracer stamped with the id registered in Foundry Control Plane."""
    connection_string = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if not connection_string:
        return None
    try:
        from langchain_azure_ai.callbacks.tracers import AzureAIOpenTelemetryTracer

        return AzureAIOpenTelemetryTracer(
            connection_string=connection_string,
            enable_content_recording=True,
            name=AGENT_ID,
            agent_id=AGENT_ID,
            auto_configure_azure_monitor=False,
        )
    except Exception:  # telemetry must never block the agent
        LOGGER.exception("LangChain OpenTelemetry tracer could not be configured")
        return None


def final_text(result: dict) -> str:
    message = result["messages"][-1]
    content = getattr(message, "content", message)
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return str(content)
