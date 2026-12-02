"""A2A server for the LangChain portfolio-analytics agent.

Serves the A2A v1.0 JSON-RPC binding with v0.3 compatibility on the same
endpoint (Foundry's GA ``a2a`` tool speaks 1.0; ``a2a_preview`` speaks 0.3),
and an agent card at ``/.well-known/agent-card.json`` that carries both the
1.0 and 0.3 fields.

Run locally::

    python -m portfolio_analytics.server      (from agents/asset_management/08_rfp_copilot)
"""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import nullcontext
from typing import Awaitable, Callable

from a2a.helpers import new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    APIKeySecurityScheme,
    SecurityRequirement,
    SecurityScheme,
    StringList,
)
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH, PROTOCOL_VERSION_0_3, PROTOCOL_VERSION_1_0
from a2a.utils.errors import UnsupportedOperationError
from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse

from .agent import AGENT_ID, build_agent, build_tracer, final_text

LOGGER = logging.getLogger("woodgrove.portfolio_analytics.server")
API_KEY_HEADER = "x-api-key"
OPEN_PATHS = {AGENT_CARD_WELL_KNOWN_PATH, "/healthz"}

Runner = Callable[[str], Awaitable[str]]


def agent_card(public_url: str) -> AgentCard:
    return AgentCard(
        name=AGENT_ID,
        description=(
            "Portfolio analytics for Woodgrove Asset Management funds, built with LangChain and "
            "hosted outside Microsoft Foundry. Computes trailing and calendar-year returns and risk "
            "statistics (volatility, Sharpe, tracking error, information ratio, beta, max drawdown, "
            "capture ratios) from the firm's return series. Synthetic demo data."
        ),
        version="1.0.0",
        provider=AgentProvider(organization="Woodgrove Asset Management - Quant Research (fictional)", url=public_url),
        supported_interfaces=[
            AgentInterface(url=public_url, protocol_binding="JSONRPC", protocol_version=PROTOCOL_VERSION_1_0),
            # Same endpoint, v0.3 compatibility enabled: lets the served card carry the
            # 0.3 fields (url, preferredTransport) that older A2A clients look for.
            AgentInterface(url=public_url, protocol_binding="JSONRPC", protocol_version=PROTOCOL_VERSION_0_3),
        ],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id="fund-risk-analytics",
                name="Fund risk and performance analytics",
                description=(
                    "Trailing risk statistics and returns for a fund versus its benchmark, "
                    "net or gross of fees, over 1, 3, 5 or 10 years."
                ),
                tags=["risk", "performance", "tracking error", "information ratio", "sharpe"],
                examples=[
                    "Compute 3-year tracking error, information ratio and Sharpe ratio for HGE, net of fees.",
                    "What was the maximum drawdown of LCP over the last 5 years?",
                ],
            )
        ],
        security_schemes={
            "apiKey": SecurityScheme(
                api_key_security_scheme=APIKeySecurityScheme(
                    location="header", name=API_KEY_HEADER, description="Shared key issued to approved callers."
                )
            )
        },
        security_requirements=[SecurityRequirement(schemes={"apiKey": StringList()})],
    )


class AnalyticsExecutor(AgentExecutor):
    """Runs one LangChain agent turn per A2A message and replies with a single Message."""

    def __init__(self, runner: Runner | None = None):
        self._runner = runner
        self._agent = None
        self._tracer = None if runner else build_tracer()

    async def _answer(self, question: str, headers: dict[str, str]) -> str:
        if self._runner:
            return await self._runner(question)
        if self._agent is None:
            self._agent = build_agent()
        config: dict = {"metadata": {"agent_id": AGENT_ID}}
        if self._tracer:
            config["callbacks"] = [self._tracer]
        propagated = self._tracer.use_propagated_context(headers=headers) if self._tracer else nullcontext()
        with propagated:
            result = await self._agent.ainvoke({"messages": [{"role": "user", "content": question}]}, config=config)
        return final_text(result)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        question = context.get_user_input().strip()
        headers = {}
        if context.call_context is not None:
            headers = context.call_context.state.get("headers", {}) or {}
        if not question:
            answer = "Send a text question about a Woodgrove fund, for example: 3-year tracking error for HGE."
        else:
            answer = await self._answer(question, headers)
        await event_queue.enqueue_event(new_text_message(answer, context_id=context.context_id))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise UnsupportedOperationError("Analytics requests complete synchronously and cannot be cancelled.")


def create_app(runner: Runner | None = None) -> FastAPI:
    public_url = os.environ.get("WOODGROVE_ANALYTICS_PUBLIC_URL", "http://localhost:8090/")
    expected_key = os.environ.get("WOODGROVE_ANALYTICS_API_KEY", "")
    card = agent_card(public_url)
    handler = DefaultRequestHandler(
        agent_executor=AnalyticsExecutor(runner), task_store=InMemoryTaskStore(), agent_card=card
    )
    app = FastAPI(title="Woodgrove portfolio analytics (A2A)", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def require_api_key(request: Request, call_next):
        if request.url.path not in OPEN_PATHS:
            supplied = request.headers.get(API_KEY_HEADER, "")
            if not expected_key:
                return JSONResponse({"error": "Agent API key is not configured."}, status_code=503)
            if not supplied or not secrets.compare_digest(supplied, expected_key):
                return JSONResponse({"error": "A valid x-api-key header is required."}, status_code=401)
        return await call_next(request)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict:
        return {"status": "ok", "agent": AGENT_ID}

    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url="/", enable_v0_3_compat=True),
    )
    _configure_telemetry(app)
    return app


def _configure_telemetry(app: FastAPI) -> None:
    if not os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        return
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        os.environ.setdefault("OTEL_SERVICE_NAME", AGENT_ID)
        configure_azure_monitor()
        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz")
    except Exception:
        LOGGER.exception("Azure Monitor telemetry could not be configured")


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8090")))


if __name__ == "__main__":
    main()
