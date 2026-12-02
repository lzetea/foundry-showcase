"""Scenario 08 configuration: names, env and Azure resource discovery.

Values come from the repo ``.env`` (git-ignored). Resource names default to the
single resource of each type in ``AZURE_RESOURCE_GROUP`` and can be overridden
with the ``WOODGROVE_*`` variables below.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv, set_key

ROOT = Path(__file__).resolve().parents[3]
SCENARIO_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "woodgrove-am"
ENV_FILE = ROOT / ".env"
# Outside the repo: OneDrive-synced folders lock files during staging and cleanup.
BUILD_DIR = Path(os.environ.get("WOODGROVE_BUILD_DIR", Path(tempfile.gettempdir()) / "woodgrove-build"))

load_dotenv(ENV_FILE, override=True)
# Optional overlay (e.g. WOODGROVE_ENV_OVERLAY=.env.fallback) to target a second deployment of the demo
# without touching the primary settings; persist() then writes to the overlay.
OVERLAY_FILE = ROOT / os.environ["WOODGROVE_ENV_OVERLAY"] if os.environ.get("WOODGROVE_ENV_OVERLAY") else None
if OVERLAY_FILE is not None:
    load_dotenv(OVERLAY_FILE, override=True)

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

AZ = shutil.which("az") or shutil.which("az.cmd") or "az"

PROJECT_NAME = os.environ.get("WOODGROVE_PROJECT_NAME", "woodgrove-rfp-demo")
ORCHESTRATOR_NAME = "woodgrove-rfp-assistant"
COMPLIANCE_NAME = "woodgrove-compliance-reviewer"
ANALYTICS_AGENT_ID = "woodgrove-analytics"
ESG_SPECIALIST_NAME = "woodgrove-esg-specialist"

MCP_CONNECTION_NAME = "woodgrove-fund-data-mcp"
COMPLIANCE_A2A_CONNECTION_NAME = "woodgrove-compliance-a2a"
ANALYTICS_A2A_CONNECTION_NAME = "woodgrove-analytics-a2a"
# Knowledge sources and bases live in the shared search service: a suffix keeps a second deployment apart.
KNOWLEDGE_SUFFIX = os.environ.get("WOODGROVE_KNOWLEDGE_SUFFIX", "").strip()
RFP_KB_NAME = f"woodgrove-rfp-library-kb{KNOWLEDGE_SUFFIX}"
COMPLIANCE_KB_NAME = f"woodgrove-compliance-kb{KNOWLEDGE_SUFFIX}"

MCP_SERVER_LABEL = "woodgrove_fund_data"
READ_TOOLS = (
    "get_firm_overview",
    "list_funds",
    "get_fund_profile",
    "get_fund_performance",
    "get_calendar_year_returns",
    "get_fund_fees",
    "get_holdings_summary",
    "get_investment_team",
    "get_rfp_draft",
)
WRITE_TOOLS = ("save_rfp_draft",)


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def require(name: str) -> str:
    value = env(name)
    if not value:
        raise SystemExit(f"{name} is not set. Add it to {ENV_FILE}.")
    return value


def persist(name: str, value: str) -> None:
    """Write a non-secret or secret value to the git-ignored .env (or the active overlay) and the process env."""
    set_key(str(OVERLAY_FILE or ENV_FILE), name, value, quote_mode="never")
    os.environ[name] = value


def orchestrator_model() -> str:
    return env("WOODGROVE_ORCHESTRATOR_MODEL", "gpt-5.4-mini")


def specialist_model() -> str:
    return env("WOODGROVE_SPECIALIST_MODEL", "gpt-5.4-mini")


def az_json(*args: str) -> object:
    result = subprocess.run([AZ, *args, "-o", "json"], capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(f"az {' '.join(args[:3])} failed: {result.stderr.strip()[:800]}")
    return json.loads(result.stdout) if result.stdout.strip() else None


@lru_cache(maxsize=None)
def resource_name(resource_type: str, override_env: str, prefix: str = "") -> str:
    """Single resource of ``resource_type`` in the resource group (or the env override)."""
    override = env(override_env)
    if override:
        return override
    group = require("AZURE_RESOURCE_GROUP")
    names = [
        item["name"]
        for item in az_json("resource", "list", "-g", group, "--resource-type", resource_type, "--query", "[].{name:name}")
        if item["name"].startswith(prefix) and "/" not in item["name"]
    ]
    if len(names) != 1:
        raise SystemExit(f"Expected one {resource_type} (prefix '{prefix}') in {group}, found {names}. Set {override_env}.")
    return names[0]


def account_name() -> str:
    return resource_name("Microsoft.CognitiveServices/accounts", "WOODGROVE_FOUNDRY_ACCOUNT_NAME", "aif-")


def project_endpoint() -> str:
    return env("WOODGROVE_PROJECT_ENDPOINT") or f"https://{account_name()}.services.ai.azure.com/api/projects/{PROJECT_NAME}"


def project_resource_id() -> str:
    return (
        f"/subscriptions/{require('AZURE_SUBSCRIPTION_ID')}/resourceGroups/{require('AZURE_RESOURCE_GROUP')}"
        f"/providers/Microsoft.CognitiveServices/accounts/{account_name()}/projects/{PROJECT_NAME}"
    )


def search_endpoint() -> str:
    return require("AZURE_AI_SEARCH_ENDPOINT").rstrip("/")


def get_project_client():
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential

    # A generous CLI timeout: long evaluation polls outlive the cached token.
    return AIProjectClient(endpoint=project_endpoint(), credential=DefaultAzureCredential(process_timeout=60))
