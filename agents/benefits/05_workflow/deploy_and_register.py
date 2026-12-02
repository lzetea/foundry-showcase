"""
Scenario 05 - Build, deploy, and register the regulatory change desk workflow on ACA.

This container owns only the topology, the deterministic scoring and the human
gate. The five analysts and writers are separate Foundry hosted agents, each
with its own image and Entra identity - see ``deploy_agents.py``.

Phases:
  1. Stage the Contoso Benefits CSVs into the build context, then ACR cloud build.
  2. ``az containerapp update`` - roll a new revision of ``ca-workflow-agent``.
     Sets APPLICATIONINSIGHTS_CONNECTION_STRING so the workflow spans reach Foundry;
     AZURE_AI_PROJECT_ENDPOINT and AZURE_CLIENT_ID already come from the bicep.
  3. Register the APIM-fronted endpoint as a Foundry project connection.
  4. Smoke-test the ``/responses`` shim through APIM.

The interactive UI is served by the same container on its own ingress FQDN,
printed at the end - APIM only fronts the ``/responses`` surface.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from agents.shared import aca_connection
from agents.shared.config import DESK_MODEL_NAME, MAF_MODEL_NAME, ROOT_DIR, get_clients

AGENT_NAME = "contoso-desk-workflow"
CONNECTION_NAME = "contoso-desk-workflow-endpoint"
CONTAINER_APP_NAME = "ca-workflow-agent"
IMAGE_REPO = "contoso-desk-workflow"
APIM_SUBROUTE = "workflow"

SRC_DIR = Path(__file__).resolve().parent / "src"
DATA_SRC = ROOT_DIR / "data" / "contoso-benefits"
DATA_FILES = ("signals.csv", "regulations.csv", "exposure.csv", "precedents.csv")

SMOKE_TEST_QUERY = "BR"


def stage_data() -> None:
    """Copy the scenario dataset into the build context.

    ``aca_connection.acr_build`` stages the Contoso Travel CSVs, so this scenario
    opts out of that and stages its own.
    """
    dst = SRC_DIR / "data"
    # Start clean: copytree never deletes, so a renamed or removed document would
    # otherwise ship in the image and stay reachable from the UI. OneDrive can keep
    # the emptied folders locked, so they may survive; stale files must not.
    shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(exist_ok=True)
    leftovers = [p for p in dst.rglob("*") if p.is_file()]
    if leftovers:
        raise RuntimeError(f"Could not clear the staged data folder: {leftovers[:3]}")
    for name in DATA_FILES:
        shutil.copy2(DATA_SRC / name, dst / name)
    # The knowledge corpus the analysts cite, so the UI can link to each document.
    md_src = DATA_SRC / "md"
    if md_src.exists():
        shutil.copytree(md_src, dst / "md", dirs_exist_ok=True)
        print(f"  Staged {len(list(md_src.glob('*.md')))} knowledge documents")
    print(f"  Staged {len(DATA_FILES)} data files into {dst}")


def main():
    print("=" * 70)
    print("Scenario 05 - Regulatory change desk (MAF workflow) on ACA via APIM")
    print("=" * 70)

    stage_data()
    image_ref = aca_connection.acr_build(IMAGE_REPO, SRC_DIR, stage_data=False)

    project_client, _ = get_clients()
    telemetry = (
        os.environ.get("TELEMETRY_CONNECTION_STRING")
        or project_client.telemetry.get_application_insights_connection_string()
        or ""
    )

    extra_env = {"MODEL_DEPLOYMENT_NAME": DESK_MODEL_NAME, "AGENT_NAME": AGENT_NAME}
    if telemetry:
        # Without this the container's workflow spans are never exported and the
        # run is not walkable in the Foundry portal.
        extra_env["APPLICATIONINSIGHTS_CONNECTION_STRING"] = telemetry
    else:
        print("  [warn] no App Insights connection string found; spans will not be exported.")

    fqdn = aca_connection.update_container_app(CONTAINER_APP_NAME, image_ref, extra_env=extra_env)

    aca_connection.ensure_foundry_connection(
        project_client,
        CONNECTION_NAME,
        APIM_SUBROUTE,
        metadata={
            "scenario": "05_workflow",
            "backend": "azure-container-apps",
            "gateway": "apim",
            "topology": "workflow-graph",
        },
    )
    aca_connection.smoke_test(APIM_SUBROUTE, SMOKE_TEST_QUERY, MAF_MODEL_NAME)

    print("\n" + "=" * 70)
    print(f"Deployed image: {image_ref}")
    print(f"Connection:     {CONNECTION_NAME}")
    print(f"Interactive UI: https://{fqdn}/")
    print("Use: python -m agents.shared.trace    --scenario 05_workflow")
    print("     python -m agents.shared.evaluate --scenario 05_workflow")
    print("=" * 70)


if __name__ == "__main__":
    main()
