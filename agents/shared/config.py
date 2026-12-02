"""
Shared configuration — loads environment variables and creates Foundry clients.

All demo scripts import from here to avoid duplicating setup logic.

Authentication: we use Microsoft Entra ID via DefaultAzureCredential. No account
keys are read or stored by this demo — the Foundry Responses / Evals / Red-Team
APIs all accept AAD tokens through the AIProjectClient.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient

# Agent output routinely contains characters cp1252 cannot encode (non-breaking
# hyphens, dashes, accented market names), which otherwise crashes any print().
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT_DIR / "data" / "contoso-travel"

# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
load_dotenv(ROOT_DIR / ".env", override=True)

ENDPOINT = os.environ.get("AZURE_AI_PROJECT_ENDPOINT", "")
MODEL_NAME = os.environ.get("AZURE_AI_MODEL_DEPLOYMENT_NAME", "gpt-5")
# Scenario 03 (MAF multi-agent) chains several sequential agent hops per turn, so
# it uses a faster/cheaper model to keep turn latency under the APIM gateway
# timeout. Override with MAF_MODEL_DEPLOYMENT_NAME.
MAF_MODEL_NAME = os.environ.get("MAF_MODEL_DEPLOYMENT_NAME", "gpt-5.4-nano")
# Scenario 05's five hosted agents: mini instead of nano, because the analysts'
# prose is shown verbatim in the desk UI and nano misread numeric comparisons.
# Override with DESK_MODEL_DEPLOYMENT_NAME.
DESK_MODEL_NAME = os.environ.get("DESK_MODEL_DEPLOYMENT_NAME", "gpt-5.4-mini")

# Azure AI Search — backs the scenario 01 Foundry IQ knowledge base. Hydrated by
# scripts/setup-env.ps1 from the `azd up` outputs (AZURE_AI_SEARCH_ENDPOINT).
SEARCH_ENDPOINT = os.environ.get("AZURE_AI_SEARCH_ENDPOINT", "")
# Subscription + resource group are needed to create the Foundry IQ RemoteTool
# project connection via Azure Resource Manager (see knowledge_setup.py).
SUBSCRIPTION_ID = os.environ.get("AZURE_SUBSCRIPTION_ID", "")
RESOURCE_GROUP = os.environ.get("AZURE_RESOURCE_GROUP", "")


def _check_env():
    """Validate that required environment variables are set."""
    if not ENDPOINT:
        print("ERROR: AZURE_AI_PROJECT_ENDPOINT is not set.")
        print(f"Copy .env.sample to .env in {ROOT_DIR} and fill in the values.")
        sys.exit(1)


def get_clients(*, allow_preview: bool = False):
    """Return ``(project_client, openai_client)`` built from the shared env."""
    _check_env()
    credential = DefaultAzureCredential()
    kwargs = {"endpoint": ENDPOINT, "credential": credential}
    if allow_preview:
        kwargs["allow_preview"] = True
    project_client = AIProjectClient(**kwargs)
    openai_client = project_client.get_openai_client()
    return project_client, openai_client


def get_credential():
    """Return a DefaultAzureCredential instance."""
    return DefaultAzureCredential()
