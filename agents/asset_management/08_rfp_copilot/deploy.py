"""Build and deploy the scenario 08 infrastructure (idempotent).

    python -m agents.asset_management.08_rfp_copilot.deploy                 # build both images + deploy
    python -m agents.asset_management.08_rfp_copilot.deploy --skip-build    # redeploy Bicep with the last images
    python -m agents.asset_management.08_rfp_copilot.deploy --project-only  # project/RBAC/APIM only, no Container Apps

Steps:
  1. Stage allowlisted build contexts (code + synthetic fixtures only) under .local/woodgrove-build.
  2. ``az acr build`` the fund API and the LangChain analytics agent.
  3. Deploy infra/scenarios/rfp-copilot.bicep; secure values go through a temporary parameters
     file that is deleted afterwards. Nothing secret is printed.
  4. Persist non-secret outputs (and generated keys) to the git-ignored .env.
  5. Smoke-test the fund API through APIM (REST and MCP) and the A2A agent card.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import requests

from .config import (
    AZ,
    BUILD_DIR,
    DATA_DIR,
    ROOT,
    SCENARIO_DIR,
    account_name,
    az_json,
    env,
    persist,
    require,
    resource_name,
)

TEMPLATE = ROOT / "infra" / "scenarios" / "rfp-copilot.bicep"
IMAGES = {
    "fund-api": ("woodgrove-fund-api", "fund_api"),
    "portfolio-analytics": ("woodgrove-analytics", "portfolio_analytics"),
}
FIXTURES = ("funds.json", "returns_monthly.csv")


def _secret(name: str) -> str:
    value = env(name)
    if len(value) < 32:
        value = secrets.token_urlsafe(40)
        persist(name, value)
    return value


def stage(key: str) -> Path:
    _, package = IMAGES[key]
    target = BUILD_DIR / f"{key}-{time.strftime('%Y%m%d%H%M%S')}"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
    shutil.copytree(SCENARIO_DIR / package, target / package, ignore=ignore)
    shutil.copytree(SCENARIO_DIR / "funddata", target / "funddata", ignore=ignore)
    (target / "data").mkdir(parents=True)
    for name in FIXTURES:
        shutil.copy2(DATA_DIR / name, target / "data" / name)
    shutil.copy2(target / package / "Dockerfile", target / "Dockerfile")
    return target


def acr_build(key: str, registry: str) -> str:
    repository, _ = IMAGES[key]
    context = stage(key)
    tag = time.strftime("%Y%m%d%H%M%S")
    image = f"{repository}:{tag}"
    print(f"==> az acr build {image}")
    # --no-logs: CLI log streaming dies on the Windows console codec; it also returns
    # once the run is queued, so poll until the tag really exists.
    subprocess.run(
        [AZ, "acr", "build", "--registry", registry, "--image", image, "--no-logs", "--platform", "linux/amd64",
         "--file", str(context / "Dockerfile"), str(context)],
        check=True, encoding="utf-8", errors="replace",
    )
    for _ in range(90):
        probe = subprocess.run(
            [AZ, "acr", "repository", "show", "--name", registry, "--image", image],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        if probe.returncode == 0:
            print(f"    pushed {image}")
            shutil.rmtree(context, ignore_errors=True)
            return f"{registry}.azurecr.io/{image}"
        time.sleep(10)
    raise SystemExit(f"{image} never appeared in {registry}; check the ACR run logs.")


def deploy(fund_image: str, analytics_image: str) -> dict:
    group = require("AZURE_RESOURCE_GROUP")
    apim = resource_name("Microsoft.ApiManagement/service", "WOODGROVE_APIM_NAME", "apim-")
    registry = require("ACR_NAME")
    parameters = {
        "accountName": account_name(),
        "searchServiceName": resource_name("Microsoft.Search/searchServices", "WOODGROVE_SEARCH_NAME", "srch-"),
        "applicationInsightsName": resource_name("Microsoft.Insights/components", "WOODGROVE_APPINSIGHTS_NAME", "appi-"),
        "applicationInsightsConnectionString": require("TELEMETRY_CONNECTION_STRING"),
        "managedEnvironmentName": resource_name("Microsoft.App/managedEnvironments", "WOODGROVE_ACA_ENVIRONMENT_NAME", "cae-"),
        "registryServer": f"{registry}.azurecr.io",
        "userAssignedIdentityName": resource_name("Microsoft.ManagedIdentity/userAssignedIdentities", "WOODGROVE_APPS_IDENTITY_NAME", "id-apps-"),
        "apimOpenAiKey": _list_subscription_key(require("APIM_OPENAI_SUBSCRIPTION_RESOURCE_ID")),
        "apimServiceName": apim,
        "fundApiImage": fund_image,
        "analyticsImage": analytics_image,
        "backendKey": _secret("WOODGROVE_BACKEND_KEY"),
        "analyticsApiKey": _secret("WOODGROVE_ANALYTICS_API_KEY"),
        "analyticsModelDeployment": env("WOODGROVE_ANALYTICS_MODEL", "gpt-5.4-mini"),
        "analyticsPublicUrl": env("WOODGROVE_ANALYTICS_A2A_URL"),
        "deployMiniModel": env("WOODGROVE_DEPLOY_MINI_MODEL", "true").lower() != "false",
    }
    payload = {
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0",
        "parameters": {key: {"value": value} for key, value in parameters.items()},
    }
    handle, path = tempfile.mkstemp(prefix="woodgrove-demo-", suffix=".parameters.json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream)
        name = f"woodgrove-demo-{time.strftime('%Y%m%d%H%M%S')}"
        print(f"==> az deployment group create {name}")
        result = az_json(
            "deployment", "group", "create", "-g", group, "-n", name,
            "--template-file", str(TEMPLATE), "--parameters", f"@{path}",
            "--query", "properties.outputs",
        )
    finally:
        os.remove(path)
    outputs = {key: value["value"] for key, value in (result or {}).items()}
    persist("WOODGROVE_PROJECT_ENDPOINT", outputs["projectEndpoint"])
    persist("WOODGROVE_MCP_SERVER_URL", outputs["mcpServerUrl"])
    persist("WOODGROVE_FUND_API_URL", outputs["fundApiUrl"])
    persist("WOODGROVE_ANALYTICS_URL", outputs["analyticsUrl"])
    persist("WOODGROVE_APIM_NAME", apim)
    return outputs


def _list_subscription_key(subscription_resource_id: str) -> str:
    """Primary key of an APIM subscription, read through ARM (never printed)."""
    url = f"https://management.azure.com{subscription_resource_id}/listSecrets?api-version=2024-06-01-preview"
    return az_json("rest", "--method", "post", "--url", url)["primaryKey"]


def apim_subscription_key() -> str:
    return _list_subscription_key(
        f"/subscriptions/{require('AZURE_SUBSCRIPTION_ID')}/resourceGroups/{require('AZURE_RESOURCE_GROUP')}"
        f"/providers/Microsoft.ApiManagement/service/{require('WOODGROVE_APIM_NAME')}/subscriptions/woodgrove-demo-foundry"
    )


def mcp_list_tools(mcp_url: str, key: str) -> list[str]:
    """Minimal streamable-HTTP MCP handshake, enough to list the tool catalog."""
    headers = {"Ocp-Apim-Subscription-Key": key, "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}

    def call(body: dict, session: str | None = None) -> tuple[dict | None, str | None]:
        extra = {"Mcp-Session-Id": session} if session else {}
        response = requests.post(mcp_url, headers={**headers, **extra}, json=body, timeout=60)
        response.raise_for_status()
        session_id = response.headers.get("Mcp-Session-Id", session)
        text = response.text.strip()
        if not text:
            return None, session_id
        if "text/event-stream" in response.headers.get("Content-Type", ""):
            data = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
            return (json.loads(data[-1]) if data else None), session_id
        return response.json(), session_id

    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "woodgrove-smoke", "version": "1.0"}}}
    _, session = call(init)
    call({"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
    listed, _ = call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session)
    return sorted(tool["name"] for tool in (listed or {}).get("result", {}).get("tools", []))


def smoke(outputs: dict) -> None:
    key = apim_subscription_key()
    gateway = outputs["mcpServerUrl"].rsplit("/woodgrove-fund-data-mcp/", 1)[0]
    print("==> smoke: fund API health", requests.get(f"{outputs['fundApiUrl']}/healthz", timeout=30).status_code)
    direct = requests.get(f"{outputs['fundApiUrl']}/funds", timeout=30).status_code
    print(f"==> smoke: direct backend call without gateway key -> {direct} (expected 401)")
    via_apim = requests.get(f"{gateway}/woodgrove-fund-data/funds", headers={"Ocp-Apim-Subscription-Key": key}, timeout=30)
    print(f"==> smoke: REST via APIM -> {via_apim.status_code}")
    tools = mcp_list_tools(outputs["mcpServerUrl"], key)
    print(f"==> smoke: MCP tools via APIM -> {tools}")
    card = requests.get(f"{outputs['analyticsUrl']}.well-known/agent-card.json", timeout=60)
    print(f"==> smoke: A2A agent card -> {card.status_code} {card.json().get('name') if card.ok else ''}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-build", action="store_true", help="Reuse WOODGROVE_FUND_API_IMAGE / WOODGROVE_ANALYTICS_IMAGE.")
    parser.add_argument("--only", choices=sorted(IMAGES), help="Build only this image; reuse the other from .env.")
    parser.add_argument("--project-only", action="store_true", help="Deploy without Container Apps.")
    parser.add_argument("--no-smoke", action="store_true")
    args = parser.parse_args()

    fund_image = analytics_image = ""
    if not args.project_only:
        registry = require("ACR_NAME")
        build_fund = not args.skip_build and args.only in (None, "fund-api")
        build_analytics = not args.skip_build and args.only in (None, "portfolio-analytics")
        fund_image = acr_build("fund-api", registry) if build_fund else require("WOODGROVE_FUND_API_IMAGE")
        if build_fund:
            persist("WOODGROVE_FUND_API_IMAGE", fund_image)
        analytics_image = acr_build("portfolio-analytics", registry) if build_analytics else require("WOODGROVE_ANALYTICS_IMAGE")
        if build_analytics:
            persist("WOODGROVE_ANALYTICS_IMAGE", analytics_image)
    outputs = deploy(fund_image, analytics_image)
    print(json.dumps({k: v for k, v in outputs.items() if k != "projectPrincipalId"}, indent=2))
    if not args.project_only and not args.no_smoke:
        smoke(outputs)


if __name__ == "__main__":
    main()
