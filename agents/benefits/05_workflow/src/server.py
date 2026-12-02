"""Scenario 05 server - one FastAPI app, three surfaces.

* ``POST /responses``      minimal OpenAI Responses shim, auto-approve mode.
                           Keeps agents.shared.{trace,evaluate} and the APIM
                           ``/agents/workflow`` route working unchanged.
* ``POST /api/runs`` + SSE interactive mode: streams every workflow event and
                           pauses at the human approval gate.
* ``GET /``                the streaming UI.

The Responses host from ``azure-ai-agentserver`` is deliberately not used here:
it cannot serialise the request-info pause that this workflow depends on.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, is_dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from workflow_app import (
    DATA_DIR,
    MODEL_DEPLOYMENT,
    WORKFLOW_IDENTIFIER,
    ApprovalDecision,
    Assessment,
    Finding,
    build_workflow,
    exposure_df,
    precedents_df,
    regulations_df,
    signals_df,
)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
# The run can idle at the approval gate; keep it alive for a live demo.
RUN_TTL_SECONDS = int(os.getenv("RUN_TTL_SECONDS", "1800"))


def _configure_telemetry() -> None:
    """Export workflow spans to the App Insights instance behind the Foundry project.

    Without this the container emits spans that go nowhere and the run is not
    walkable in the Foundry portal.
    """
    connection_string = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip()
    try:
        from agent_framework.observability import create_resource, enable_instrumentation

        if connection_string:
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(
                connection_string=connection_string,
                resource=create_resource(),
            )
            logger.info("Azure Monitor tracing enabled for %s", WORKFLOW_IDENTIFIER)
        else:
            logger.warning(
                "APPLICATIONINSIGHTS_CONNECTION_STRING is not set; workflow spans "
                "will not reach the Foundry portal."
            )
        enable_instrumentation(enable_sensitive_data=True)
    except Exception:  # noqa: BLE001 - telemetry must never take the app down
        logger.exception("Could not configure telemetry; continuing without it.")


# ---------------------------------------------------------------------------
# Event serialisation
# ---------------------------------------------------------------------------


def _summarise(data: Any) -> dict[str, Any]:
    """Pull the few fields the UI renders out of a workflow event payload."""
    if isinstance(data, list):
        merged: dict[str, Any] = {}
        for item in data:
            merged.update(_summarise(item))
        return merged
    if isinstance(data, Finding):
        return {"text": data.text, "author": data.author}
    if isinstance(data, Assessment):
        return {
            "severity": data.severity,
            "score": data.score,
            "rationale": data.rationale,
            "decision": data.decision,
            "signal": asdict(data.signal),
        }
    if isinstance(data, str):
        return {"text": data}
    if is_dataclass(data) and not isinstance(data, type):
        return {"detail": asdict(data)}
    return {}


def _attr(event: Any, name: str) -> Any:
    """WorkflowEvent exposes several properties that raise on the wrong event type."""
    try:
        return getattr(event, name, None)
    except Exception:  # noqa: BLE001
        return None


def _event_payload(event: Any) -> dict[str, Any] | None:
    kind = event.type
    if kind in {"status", "superstep_started", "superstep_completed", "data"}:
        return None

    payload: dict[str, Any] = {"type": kind}
    executor_id = _attr(event, "executor_id") or _attr(event, "source_executor_id")
    if executor_id:
        payload["executor_id"] = executor_id

    if kind == "request_info":
        payload["request_id"] = event.request_id
        request = _attr(event, "data")
        assessment = getattr(request, "assessment", None)
        if assessment is not None:
            payload["assessment"] = _summarise(assessment)
        return payload

    if kind in {"failed", "error", "executor_failed", "warning"}:
        payload["message"] = str(_attr(event, "data") or "")[:500]
        return payload

    payload.update(_summarise(_attr(event, "data")))
    return payload


# ---------------------------------------------------------------------------
# Run state
# ---------------------------------------------------------------------------


@dataclass
class Run:
    id: str
    query: str
    workflow: Any
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    pending_request_id: str | None = None
    trace_id: str = ""
    root_span: Any = None
    task: asyncio.Task[None] | None = None
    created_at: float = field(default_factory=time.time)
    finished: bool = False


_RUNS: dict[str, Run] = {}


def _reap_expired() -> None:
    cutoff = time.time() - RUN_TTL_SECONDS
    for run_id in [r.id for r in _RUNS.values() if r.created_at < cutoff]:
        _RUNS.pop(run_id, None)


async def _drive(run: Run, message: str | None = None, responses: dict[str, Any] | None = None) -> None:
    """Drive one leg of the workflow, pushing every event onto the run's queue."""
    from opentelemetry import trace as otel_trace

    run.pending_request_id = None
    try:
        with otel_trace.use_span(run.root_span, end_on_exit=False):
            stream = run.workflow.run(
                message,
                stream=True,
                responses=responses,
                include_status_events=True,
            )
            async for event in stream:
                if event.type == "request_info":
                    run.pending_request_id = event.request_id
                payload = _event_payload(event)
                if payload is not None:
                    await run.queue.put(payload)
    except Exception as exc:  # noqa: BLE001 - surface the failure to the UI
        logger.exception("Workflow run %s failed", run.id)
        await run.queue.put({"type": "error", "message": str(exc)[:500]})
        run.pending_request_id = None

    if run.pending_request_id is None:
        run.finished = True
        run.root_span.end()
        await run.queue.put({"type": "done"})


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


class StartRun(BaseModel):
    query: str


class Decision(BaseModel):
    decision: str
    note: str = ""


app = FastAPI(title="Contoso Benefits regulatory change desk (demo)")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "workflow": WORKFLOW_IDENTIFIER, "model": MODEL_DEPLOYMENT}


@app.get("/api/signals")
async def list_signals() -> list[dict[str, Any]]:
    return signals_df.to_dict(orient="records")


@app.get("/api/markets")
async def list_markets() -> list[dict[str, Any]]:
    """Radar rows: one open signal per market, joined to the desk's own exposure and rule facts.

    Severity is deliberately absent - it is what the workflow produces.
    """
    exposure = exposure_df.set_index("country_code").to_dict(orient="index")
    regulations = regulations_df.set_index("country_code").to_dict(orient="index")
    precedent_counts = precedents_df.groupby("country_code").size().to_dict()

    rows: list[dict[str, Any]] = []
    for signal in signals_df.to_dict(orient="records"):
        code = signal["country_code"]
        rows.append(
            {
                "signal": signal,
                "exposure": exposure.get(code, {}),
                "regulation": regulations.get(code, {}),
                "precedent_count": int(precedent_counts.get(code, 0)),
            }
        )
    rows.sort(key=lambda r: r["exposure"].get("benefit_volume_eur_m", 0), reverse=True)
    return rows


# ---------------------------------------------------------------------------
# Knowledge documents - what the analysts cite
# ---------------------------------------------------------------------------

KNOWLEDGE_DIR = DATA_DIR / "md"
if not KNOWLEDGE_DIR.exists():
    # Same fallback as the datasets: staged into the image, repo copy for local runs.
    KNOWLEDGE_DIR = Path(__file__).resolve().parents[4] / "data" / "contoso-benefits" / "md"
KNOWLEDGE_DIR = KNOWLEDGE_DIR.resolve()


def _doc_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


@app.get("/api/documents")
async def list_documents() -> dict[str, str]:
    """Document id -> title, so the UI can label citation chips."""
    if not KNOWLEDGE_DIR.exists():
        return {}
    return {
        path.stem: _doc_title(path.read_text(encoding="utf-8"), path.stem)
        for path in sorted(KNOWLEDGE_DIR.glob("*.md"))
    }


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _render_markdown(text: str) -> str:
    """Minimal markdown -> HTML. The corpus is plain prose, headings, bullets and bold."""
    out: list[str] = []
    in_list = False
    for raw in text.splitlines():
        line = html.escape(raw)
        line = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line)
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        heading = re.match(r"^(#{1,4})\s+(.*)$", line)
        if bullet:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{bullet.group(1)}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if heading:
            level = len(heading.group(1))
            title = heading.group(2)
            # Anchors let a citation deep-link to the exact section.
            out.append(f'<h{level} id="{_slug(title)}">{title}</h{level}>')
        elif line.strip():
            out.append(f"<p>{line}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


@app.get("/docs/{doc_id}")
async def get_document(doc_id: str) -> HTMLResponse:
    # Reject traversal: only ever open a .md directly inside the corpus.
    path = (KNOWLEDGE_DIR / f"{doc_id}.md").resolve()
    if not path.is_file() or path.parent != KNOWLEDGE_DIR:
        raise HTTPException(status_code=404, detail="Unknown document")

    text = path.read_text(encoding="utf-8")
    body = _render_markdown(text)
    title = html.escape(_doc_title(text, doc_id))
    return HTMLResponse(
        f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>
<title>{title} &middot; Contoso Benefits knowledge (synthetic)</title><style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
 background:#f4f5fa;color:#1c2033;margin:0;padding:0;line-height:1.6}}
.bar{{background:linear-gradient(110deg,#0C3B5E,#0F548C);color:#fff;padding:14px 26px;font-weight:700}}
.bar span{{font-weight:400;color:#CFE4FA;font-size:12px;margin-left:10px}}
main{{max-width:820px;margin:24px auto;background:#fff;border:1px solid #e6e8f2;border-radius:14px;padding:28px 34px;
 box-shadow:0 1px 3px rgba(20,22,40,.08),0 6px 24px rgba(20,22,40,.06)}}
h1{{font-size:22px;margin:0 0 18px;color:#0C3B5E}}
h2{{font-size:16px;margin:26px 0 8px;color:#0C3B5E;scroll-margin-top:20px}}
h2:target{{background:#fff8d6;border-radius:6px;padding:4px 8px;margin-left:-8px}}
p{{margin:8px 0;font-size:14px}} li{{font-size:14px;margin:4px 0}}
strong{{color:#0C3B5E}}
</style></head><body>
<div class="bar">Contoso Benefits &middot; knowledge base (synthetic demo document)<span>{html.escape(doc_id)}.md</span></div>
<main>{body}</main></body></html>"""
    )


@app.post("/api/runs")
async def start_run(body: StartRun) -> dict[str, str]:
    from opentelemetry import trace as otel_trace

    _reap_expired()
    tracer = otel_trace.get_tracer(WORKFLOW_IDENTIFIER)
    span = tracer.start_span(f"regulatory-desk {body.query}")
    span.set_attribute("regulatory.query", body.query)
    span.set_attribute("regulatory.scenario", "05_workflow")
    raw_trace_id = span.get_span_context().trace_id

    run = Run(
        id=uuid.uuid4().hex,
        query=body.query,
        workflow=build_workflow(auto_approve=False),
        root_span=span,
        # Zero when no exporter is configured (local runs without App Insights).
        trace_id=format(raw_trace_id, "032x") if raw_trace_id else "",
    )
    _RUNS[run.id] = run
    run.task = asyncio.create_task(_drive(run, message=body.query))
    return {"run_id": run.id, "trace_id": run.trace_id}


@app.get("/api/runs/{run_id}/events")
async def stream_events(run_id: str) -> StreamingResponse:
    run = _RUNS.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")

    async def generator():
        while True:
            try:
                payload = await asyncio.wait_for(run.queue.get(), timeout=20)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield f"data: {json.dumps(payload)}\n\n"
            if payload.get("type") == "done":
                return

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/runs/{run_id}/decision")
async def submit_decision(run_id: str, body: Decision) -> dict[str, str]:
    run = _RUNS.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown run")
    if run.pending_request_id is None:
        raise HTTPException(status_code=409, detail="Run is not waiting for a decision")

    decision = body.decision.strip().lower()
    if decision not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'")

    responses = {run.pending_request_id: ApprovalDecision(decision=decision, note=body.note)}
    run.task = asyncio.create_task(_drive(run, responses=responses))
    return {"status": "resumed"}


def _extract_input(raw: Any) -> str:
    """Accept both the string and the structured form of the Responses `input` field."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts: list[str] = []
        for item in raw:
            content = item.get("content") if isinstance(item, dict) else None
            if isinstance(content, str):
                parts.append(content)
            elif isinstance(content, list):
                parts += [c.get("text", "") for c in content if isinstance(c, dict)]
        return "\n".join(p for p in parts if p)
    return ""


@app.post("/responses")
async def responses(body: dict[str, Any]) -> dict[str, Any]:
    """Non-interactive entry point: runs the graph end to end with the gate auto-approved."""
    query = _extract_input(body.get("input"))
    workflow = build_workflow(auto_approve=True)
    result = await workflow.run(query)
    outputs = result.get_outputs() if hasattr(result, "get_outputs") else []
    text = "\n\n".join(str(o) for o in outputs) if outputs else ""

    return {
        "id": f"resp_{uuid.uuid4().hex}",
        "object": "response",
        "created_at": int(time.time()),
        "status": "completed",
        "model": body.get("model") or MODEL_DEPLOYMENT,
        "output": [
            {
                "type": "message",
                "id": f"msg_{uuid.uuid4().hex}",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.on_event("startup")
async def _startup() -> None:
    _configure_telemetry()


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8088")))
