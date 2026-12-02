"""Authenticated remote MCP tools; all business data and writes are synthetic."""

from __future__ import annotations

import argparse
import importlib
import logging
import os
import secrets
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from opentelemetry import trace
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .store import DemoStore

ROOT = Path(__file__).resolve().parents[3]
LOGGER = logging.getLogger("contoso.mock_tools")
TRACER = trace.get_tracer("contoso.mock_tools")


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    base_url: str = "http://127.0.0.1:8091"
    database: Path = ROOT / ".local" / "contoso-demo.sqlite3"
    allowed_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(self.api_key) < 32 or not self.api_key.isascii() or any(
            ord(char) < 33 or ord(char) > 126 for char in self.api_key
        ):
            raise ValueError("CONTOSO_MOCK_API_KEY must be a printable ASCII token of at least 32 characters.")
        parsed = urlsplit(self.base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("CONTOSO_MOCK_BASE_URL must be an HTTP(S) base URL without credentials or query.")
        if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Remote tool endpoints require HTTPS.")

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv(ROOT / ".env")
        return cls(
            api_key=os.environ.get("CONTOSO_MOCK_API_KEY", ""),
            base_url=os.environ.get("CONTOSO_MOCK_BASE_URL", "http://127.0.0.1:8091").rstrip("/"),
            database=Path(os.environ.get("CONTOSO_MOCK_DB", str(ROOT / ".local" / "contoso-demo.sqlite3"))),
            allowed_hosts=tuple(filter(None, os.environ.get("CONTOSO_MOCK_ALLOWED_HOSTS", "").split(","))),
        )


class BearerAuthMiddleware:
    def __init__(self, app: ASGIApp, api_key: str):
        self.app = app
        self.expected = f"Bearer {api_key}".encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            authorization = dict(scope["headers"]).get(b"authorization", b"")
            if not secrets.compare_digest(authorization, self.expected):
                LOGGER.warning("Rejected unauthenticated MCP request")
                response = JSONResponse(
                    {"error": "Authentication required."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _tracked(function):
    @wraps(function)
    def call(*args, **kwargs):
        with TRACER.start_as_current_span(f"execute_tool {function.__name__}") as span:
            span.set_attribute("gen_ai.tool.name", function.__name__)
            span.set_attribute("demo.synthetic", True)
            try:
                return function(*args, **kwargs)
            except ValueError as exc:
                LOGGER.warning("Rejected %s: %s", function.__name__, exc)
                raise ToolError(str(exc)) from exc

    return call


def _source_urls(value, base_url: str):
    if isinstance(value, dict):
        result = {key: _source_urls(item, base_url) for key, item in value.items()}
        if isinstance(result.get("source_path"), str):
            result["source_url"] = f"{base_url}{result['source_path']}"
        return result
    if isinstance(value, list):
        return [_source_urls(item, base_url) for item in value]
    return value


def create_app(settings: Settings) -> ASGIApp:
    support = importlib.import_module("agents.benefits.06_l1_support.domain")
    review = importlib.import_module("agents.benefits.07_service_review.domain")
    store = DemoStore(settings.database)
    base_url = settings.base_url.rstrip("/")
    host = urlsplit(base_url).netloc
    mcp = FastMCP(
        "Contoso Benefits synthetic demo systems",
        instructions="All business data is synthetic. Writes create only mock records, never real tickets or messages.",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["localhost:*", "127.0.0.1:*", host, *settings.allowed_hosts],
            allowed_origins=[base_url, "http://localhost:*", "http://127.0.0.1:*"],
        ),
    )
    read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @mcp.tool(annotations=read)
    @_tracked
    def list_demo_personas() -> list[dict[str, object]]:
        """List fictional demo employees. These are NOT the signed-in Teams user's identity."""
        return support.list_personas()

    @mcp.tool(annotations=read)
    @_tracked
    def get_employee_context(persona_id: str) -> dict[str, object]:
        """Get a selected fictional employee's team, locale and device (mock Work IQ context)."""
        return support.get_employee_context(persona_id)

    @mcp.tool(annotations=read)
    @_tracked
    def search_support_runbooks(query: str, language: str = "es") -> dict[str, object]:
        """Search mock Confluence pages with source URLs; this fallback is NOT live Foundry IQ."""
        return _source_urls(support.search_runbooks(query, language), base_url)

    @mcp.tool(annotations=read)
    @_tracked
    def get_service_status(service_id: str, country: str) -> dict[str, object]:
        """Read the synthetic service-status snapshot and open incidents; not a live Fabric query."""
        return _source_urls(support.get_service_status(service_id, country), base_url)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    @_tracked
    def draft_support_ticket(
        persona_id: str,
        service_id: str,
        summary: str,
        impact: Literal["single_user", "multiple_users", "country"] = "single_user",
        urgency: Literal["low", "medium", "high"] = "medium",
    ) -> dict[str, object]:
        """Save an immutable mock ticket draft with server-calculated category and priority; no ticket yet."""
        return store.draft_ticket(support.draft_ticket(persona_id, service_id, summary, impact, urgency))

    @mcp.tool(annotations=write)
    @_tracked
    def create_support_ticket(draft_id: str) -> dict[str, object]:
        """After user approval, create a mock ServiceNow ticket from a draft. Replays return the same ticket."""
        return store.create_ticket(draft_id)

    @mcp.tool(annotations=read)
    @_tracked
    def get_support_ticket(ticket_number: str) -> dict[str, object]:
        """Retrieve a persisted MOCK-INC ticket for the simulated service-delivery view."""
        return store.get_ticket(ticket_number)

    @mcp.tool(annotations=read)
    @_tracked
    def get_service_kpis(country: str, month: str) -> dict[str, object]:
        """Compute synthetic country/month KPIs and SLA status from raw counters (month YYYY-MM)."""
        return _source_urls(review.get_service_kpis(country, month), base_url)

    @mcp.tool(annotations=write)
    @_tracked
    def build_service_review(country: str, month: str) -> dict[str, object]:
        """Build and persist a deterministic mock service-review pack; same facts produce the same report ID."""
        pack = _source_urls(review.build_review_pack(country, month), base_url)
        pack["markdown"] = pack["markdown"].replace("](/knowledge/", f"]({base_url}/knowledge/")
        saved = store.save_report(pack)
        saved["download_url"] = f"{base_url}/reports/{saved['report_id']}"
        return saved

    @mcp.tool(annotations=read)
    @_tracked
    def get_service_review(report_id: str) -> dict[str, object]:
        """Retrieve the exact saved service-review pack, not a model-generated replacement."""
        saved = store.get_report(report_id)
        saved["download_url"] = f"{base_url}/reports/{saved['report_id']}"
        return saved

    @mcp.tool(annotations=read)
    @_tracked
    def get_delivery_targets(country: str) -> list[dict[str, object]]:
        """List synthetic service-delivery managers for a country; destinations never identify real employees."""
        return review.get_delivery_targets(country)

    @mcp.tool(annotations=write)
    @_tracked
    def distribute_service_review(report_id: str, channel: Literal["teams", "outlook"] = "teams") -> dict[str, object]:
        """After approval, record mock distribution. No actual Teams posts or Outlook emails are sent."""
        report = store.get_report(report_id)
        return store.distribute_report(report_id, channel, review.get_delivery_targets(report["country"]))

    documents = {
        document["source_path"]: document
        for document in [*support.knowledge_documents(), *review.knowledge_documents()]
    }

    @mcp.custom_route("/healthz", methods=["GET"])
    async def health(_request: Request):
        return JSONResponse({"status": "ok", "synthetic": True, "service": "contoso-demo-tools"})

    @mcp.custom_route("/knowledge/{area}/{document}", methods=["GET"])
    async def knowledge(request: Request):
        document = documents.get(request.url.path)
        if document is None:
            return PlainTextResponse("Synthetic document not found.", status_code=404)
        return PlainTextResponse(
            f"SYNTHETIC DEMO DOCUMENT - NOT CONTOSO BENEFITS POLICY\n\n{document['title']}\n\n{document['content']}",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @mcp.custom_route("/reports/{report_id}", methods=["GET"])
    async def download(request: Request):
        try:
            report = store.get_report(request.path_params["report_id"])
        except ValueError:
            return PlainTextResponse("Synthetic review pack not found.", status_code=404)
        return PlainTextResponse(
            report["markdown"],
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="mock-service-review-{report["report_id"]}.md"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    return BearerAuthMiddleware(mcp.streamable_http_app(), settings.api_key)


def configure_telemetry(connection: str | None) -> bool:
    """Export tool spans when possible; tracing problems must never stop the tools."""
    if not connection:
        LOGGER.warning("No Application Insights connection configured; tool spans will not be exported.")
        return False
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(connection_string=connection)
    except Exception:  # noqa: BLE001 - optional observability must not crash the service
        LOGGER.exception("Azure Monitor setup failed; the tools keep running without exported spans.")
        return False
    return True


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8091)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    configure_telemetry(
        os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING") or os.environ.get("TELEMETRY_CONNECTION_STRING")
    )
    uvicorn.run(create_app(settings), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
