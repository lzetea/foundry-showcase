"""Run the scenario 05 workflow from the terminal, approval gate included.

    python -m agents.benefits.05_workflow.run_local --signal BR
    python -m agents.benefits.05_workflow.run_local --signal CZ --decision reject
    python -m agents.benefits.05_workflow.run_local --signal BR --trace azure-monitor
    python -m agents.benefits.05_workflow.run_local --serve        # UI on http://localhost:8088

Model calls go through the same APIM AI Gateway the container uses; the two
``AZURE_OPENAI_*`` values the container gets from ACA are derived here from the
APIM entries in ``.env``.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
sys.path.insert(0, str(SRC_DIR))

from agents.shared import aca_connection  # noqa: E402
from agents.shared.config import MAF_MODEL_NAME  # noqa: E402


def hydrate_gateway_env() -> None:
    """Point the workflow at the APIM /openai route, as update_container_app does."""
    if os.getenv("AZURE_OPENAI_ENDPOINT") and os.getenv("AZURE_OPENAI_API_KEY"):
        return

    # The SDK appends /openai/deployments/... itself, so the base must not end in /openai.
    base = aca_connection.require_env("APIM_OPENAI_GATEWAY_URL").rstrip("/")
    if base.endswith("/openai"):
        base = base[: -len("/openai")]

    os.environ["AZURE_OPENAI_ENDPOINT"] = base
    os.environ["AZURE_OPENAI_API_KEY"] = aca_connection._apim_subscription_key(
        aca_connection.require_env("APIM_OPENAI_SUBSCRIPTION_RESOURCE_ID")
    )
    os.environ.setdefault(
        "AZURE_OPENAI_API_VERSION", os.getenv("APIM_OPENAI_API_VERSION", "2024-10-21")
    )
    os.environ.setdefault("MODEL_DEPLOYMENT_NAME", MAF_MODEL_NAME)


def configure_tracing(mode: str) -> None:
    if mode == "none":
        return

    from agent_framework.observability import create_resource, enable_instrumentation

    if mode == "console":
        os.environ["ENABLE_CONSOLE_EXPORTERS"] = "true"
        from agent_framework.observability import configure_otel_providers

        configure_otel_providers()
    else:
        from azure.monitor.opentelemetry import configure_azure_monitor

        from agents.shared.config import get_clients

        project_client, _ = get_clients()
        connection_string = (
            os.getenv("TELEMETRY_CONNECTION_STRING")
            or project_client.telemetry.get_application_insights_connection_string()
        )
        configure_azure_monitor(connection_string=connection_string, resource=create_resource())
        print("Tracing to Application Insights; view it in Foundry portal -> Tracing.\n")

    enable_instrumentation(enable_sensitive_data=True)


async def drive(workflow, message=None, responses=None) -> tuple[str | None, object]:
    """Stream one leg of the run, printing node transitions. Returns any pending request."""
    pending_id, pending_data = None, None
    stream = workflow.run(message, stream=True, responses=responses, include_status_events=True)
    async for event in stream:
        if event.type == "executor_invoked":
            print(f"  -> {event.executor_id}")
        elif event.type == "request_info":
            pending_id, pending_data = event.request_id, event.data
        elif event.type == "output":
            print("\n" + "=" * 70)
            print(event.data)
            print("=" * 70)
        elif event.type in {"error", "executor_failed", "failed"}:
            print(f"  !! {event.type}: {event.data}", file=sys.stderr)
    return pending_id, pending_data


async def main_async(args: argparse.Namespace) -> None:
    from workflow_app import ApprovalDecision, build_workflow

    workflow = build_workflow(auto_approve=False)

    print(f"\nSignal: {args.signal}\n" + "-" * 70)
    request_id, request = await drive(workflow, message=args.signal)

    if request_id is None:
        return

    assessment = request.assessment
    print("\n" + "-" * 70)
    print(f"Severity: {assessment.severity} (score {assessment.score})")
    for reason in assessment.rationale:
        print(f"  - {reason}")

    decision = args.decision or input("\nApprove escalation? [approve/reject]: ").strip().lower()
    if decision not in {"approve", "reject"}:
        decision = "reject"
    print(f"Decision: {decision}\n" + "-" * 70)

    await drive(
        workflow,
        responses={request_id: ApprovalDecision(decision=decision, note=args.note)},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the regulatory change desk workflow locally.")
    parser.add_argument("--signal", help="Signal id, country code or country name.")
    parser.add_argument("--decision", choices=["approve", "reject"], help="Skip the prompt.")
    parser.add_argument("--note", default="", help="Decision note recorded on the assessment.")
    parser.add_argument("--serve", action="store_true", help="Serve the UI instead of a CLI run.")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument(
        "--trace", choices=["none", "console", "azure-monitor"], default="none",
    )
    args = parser.parse_args()

    hydrate_gateway_env()

    if args.serve:
        import uvicorn

        from server import app

        print(f"UI on http://localhost:{args.port}")
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return

    if not args.signal:
        parser.error("--signal is required unless --serve is used")

    configure_tracing(args.trace)
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
