"""Deploy only the new mock-tool backend; never publishes agents or changes existing apps."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from .server import ROOT, Settings

APP_NAME = "ca-contoso-demo-tools"
IMAGE_REPOSITORY = "contoso-demo-tools"


def stage_context(destination: Path) -> None:
    """Explicit allowlist keeps .env, local state, other datasets and source out of ACR uploads."""
    package = destination / "agents" / "benefits"
    package.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "agents" / "__init__.py", destination / "agents" / "__init__.py")
    shutil.copy2(ROOT / "agents" / "benefits" / "__init__.py", package / "__init__.py")
    for scenario in ("06_l1_support", "07_service_review"):
        target = package / scenario
        target.mkdir()
        for filename in ("__init__.py", "domain.py"):
            shutil.copy2(ROOT / "agents" / "benefits" / scenario / filename, target / filename)
    runtime = package / "tools"
    runtime.mkdir()
    for filename in ("__init__.py", "server.py", "store.py"):
        shutil.copy2(ROOT / "agents" / "benefits" / "tools" / filename, runtime / filename)
    data = destination / "data" / "contoso-benefits"
    data.mkdir(parents=True)
    for filename in ("support.json", "service_review.json"):
        shutil.copy2(ROOT / "data" / "contoso-benefits" / filename, data / filename)
    for filename in ("Dockerfile", "requirements.txt"):
        shutil.copy2(ROOT / "agents" / "benefits" / "tools" / filename, destination / filename)


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Set {name} before deploying the new tool service.")
    return value


def _run(az: str, arguments: list[str]) -> str:
    result = subprocess.run([az, *arguments], capture_output=True, encoding="utf-8", errors="replace", timeout=1200)
    if result.returncode:
        raise RuntimeError(f"Azure CLI {arguments[0]} failed (exit {result.returncode}): {result.stderr.strip()}")
    return result.stdout


def _wait_for_build(az: str, registry: str, subscription: str, run_id: str) -> None:
    if not run_id:
        raise RuntimeError("ACR did not return a build run ID.")
    for _ in range(120):
        status = _run(az, [
            "acr", "task", "show-run", "--registry", registry, "--subscription", subscription,
            "--run-id", run_id, "--query", "status", "--output", "tsv",
        ]).strip()
        if status == "Succeeded":
            return
        if status not in {"Queued", "Started", "Running"}:
            raise RuntimeError(f"ACR build {run_id} ended with status {status!r}. Inspect its build logs.")
        time.sleep(5)
    raise TimeoutError(f"ACR build {run_id} did not complete within ten minutes.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="Explicitly authorize creating/updating ca-contoso-demo-tools.")
    parser.add_argument("--stage-only", type=Path, help="Write a clean image build context locally; no Azure calls.")
    parser.add_argument("--gateway-base-url", default="", help="Optional preconfigured APIM base URL; no APIM changes are made.")
    args = parser.parse_args()
    if args.stage_only:
        destination = args.stage_only.resolve()
        if destination.exists():
            parser.error("--stage-only requires a new directory, so unrelated files cannot enter the build context.")
        stage_context(destination)
        print(f"Staged synthetic runtime only: {destination}")
        return
    if not args.confirm:
        parser.error("Use --confirm to authorize this separate Azure deployment, or --stage-only for a local build.")
    load_dotenv(ROOT / ".env")
    az = shutil.which("az")
    if not az:
        parser.error("Azure CLI is not installed. Install it and authenticate before deploying.")
    registry = _required("ACR_NAME")
    resource_group = _required("AZURE_RESOURCE_GROUP")
    subscription = _required("AZURE_SUBSCRIPTION_ID")
    environment_name = _required("CONTOSO_ACA_ENVIRONMENT_NAME")
    identity_id = _required("CONTOSO_ACR_IDENTITY_RESOURCE_ID")
    settings = Settings.from_env()
    if args.gateway_base_url:
        from agents.benefits.common import remote_base_url

        remote_base_url(args.gateway_base_url)
        if os.environ.get("CONTOSO_APIM_SERVICE_NAME"):
            parser.error("Use either CONTOSO_APIM_SERVICE_NAME or --gateway-base-url, not both.")
    environment = json.loads(_run(az, [
        "containerapp", "env", "show", "--name", environment_name,
        "--resource-group", resource_group, "--subscription", subscription, "--output", "json",
    ]))
    registry_server = _run(az, [
        "acr", "show", "--name", registry, "--subscription", subscription,
        "--query", "loginServer", "--output", "tsv",
    ]).strip()
    if not registry_server:
        raise RuntimeError("ACR did not return a login server.")
    tag = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + f"-{uuid4().hex[:8]}"
    image = f"{IMAGE_REPOSITORY}:{tag}"
    with tempfile.TemporaryDirectory(prefix="contoso-demo-build-") as temporary:
        context = Path(temporary) / "context"
        stage_context(context)
        print("Cloud-building the allowlisted synthetic tool service (no .env or workspace upload).")
        run_id = _run(az, [
            "acr", "build", "--registry", registry, "--subscription", subscription,
            "--image", image, "--platform", "linux/amd64",
            "--file", str(context / "Dockerfile"), "--no-logs",
            "--query", "runId", "--output", "tsv", str(context),
        ]).strip()
        _wait_for_build(az, registry, subscription, run_id)
        _run(az, [
            "acr", "repository", "show", "--name", registry, "--subscription", subscription,
            "--image", image, "--output", "none",
        ])
        parameters = {
            "managedEnvironmentName": environment_name,
            "location": environment["location"],
            "userAssignedIdentityId": identity_id,
            "registryServer": registry_server,
            "image": f"{registry_server}/{image}",
            "appName": APP_NAME,
            "mockApiKey": settings.api_key,
            "applicationInsightsConnectionString": os.environ.get("TELEMETRY_CONNECTION_STRING", ""),
            "publicBaseUrl": args.gateway_base_url.rstrip("/"),
            "apimServiceName": os.environ.get("CONTOSO_APIM_SERVICE_NAME", ""),
        }
        parameter_file = Path(temporary) / "parameters.json"
        parameter_file.write_text(
            json.dumps({
                "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
                "contentVersion": "1.0.0.0",
                "parameters": {name: {"value": value} for name, value in parameters.items()},
            }),
            encoding="utf-8",
        )
        print(f"Deploying only {APP_NAME}; the existing scenarios and Teams agents are not changed.")
        output = _run(az, [
            "deployment", "group", "create", "--name", f"contoso-demo-{tag}",
            "--resource-group", resource_group, "--subscription", subscription,
            "--template-file", str(ROOT / "infra" / "scenarios" / "benefits-tools.bicep"),
            "--parameters", f"@{parameter_file}", "--query", "properties.outputs", "--output", "json",
        ])
    values = json.loads(output)
    print(f"Tool base URL: {values['baseUrl']['value']}")
    print("Set CONTOSO_MOCK_BASE_URL to that URL, run agents.benefits.tools.setup, then create the two agents.")
    print("Replica-local synthetic state resets when the replica is replaced. Do not scale beyond one replica.")


if __name__ == "__main__":
    main()
