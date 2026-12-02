"""
Scenario 05 — build and register the five Foundry hosted analyst agents.

Each agent is a **separate image in its own ACR repository** and a separate
Foundry hosted-agent asset, so they version, scale and deploy independently.

For each agent:
  1. Stage the shared bootstrap (hosting.py, knowledge.py, Dockerfile,
     requirements.txt) and any data slice into the agent's build context.
  2. ``az acr build`` -> <acr>/contoso-desk-<agent>:<timestamp>
  3. ``agents.create_version(name, HostedAgentDefinition(image=...))`` so it
     appears under Operate > Agents.

Usage:
    python -m agents.benefits.05_workflow.deploy_agents                # all five
    python -m agents.benefits.05_workflow.deploy_agents --only rules_analyst
    python -m agents.benefits.05_workflow.deploy_agents --skip-build   # re-register only
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from azure.ai.projects.models import HostedAgentDefinition

from agents.shared.aca_connection import AZ, require_env
from agents.shared.config import DESK_MODEL_NAME, ROOT_DIR, SEARCH_ENDPOINT, get_clients

HOSTED_DIR = Path(__file__).resolve().parent / "hosted"
COMMON_DIR = HOSTED_DIR / "_common"
DATA_DIR = ROOT_DIR / "data" / "contoso-benefits"

# The hosting package requires the 2.0.0 Responses line; declaring 1.0.0 makes
# every call fail inside the container with a protocol-mismatch error.
RESPONSES_PROTOCOL_VERSION = "2.0.0"

# folder -> (foundry agent name, data files staged into the image)
AGENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "rules_analyst": ("contoso-desk-rules-analyst", ()),
    "exposure_analyst": ("contoso-desk-exposure-analyst", ("exposure.csv",)),
    "precedent_analyst": ("contoso-desk-precedent-analyst", ()),
    "escalation_writer": ("contoso-desk-escalation-writer", ()),
    "watch_note_writer": ("contoso-desk-watch-note-writer", ()),
}

_COMMON_FILES = ("hosting.py", "knowledge.py", "Dockerfile", "requirements.txt", "constraints.txt")


def stage(folder: str, data_files: tuple[str, ...]) -> Path:
    """Copy the shared bootstrap + data slice into the agent's build context."""
    src = HOSTED_DIR / folder
    for name in _COMMON_FILES:
        shutil.copy2(COMMON_DIR / name, src / name)
    if data_files:
        dst = src / "data"
        dst.mkdir(exist_ok=True)
        for name in data_files:
            shutil.copy2(DATA_DIR / name, dst / name)
    return src


def acr_build(repo: str, src: Path) -> str:
    acr = require_env("ACR_NAME")
    image = f"{repo}:{time.strftime('%Y%m%d%H%M')}"
    full_ref = f"{acr}.azurecr.io/{image}"
    print(f"  az acr build --image {image}")
    # --no-logs: the CLI streams build logs through colorama, which encodes via the
    # Windows console codec and dies on the accented scheme names in our instructions.
    result = subprocess.run(
        [AZ, "acr", "build", "--registry", acr, "--image", image, "--no-logs",
         "--platform", "linux/amd64", "--file", str(src / "Dockerfile"), str(src)],
        encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        print(f"  ERROR: ACR build failed for {repo} (exit {result.returncode}).", file=sys.stderr)
        sys.exit(1)
    # --no-logs returns once the run is queued, so confirm the tag really landed.
    for _ in range(60):
        probe = subprocess.run(
            [AZ, "acr", "repository", "show", "--name", acr, "--image", image],
            capture_output=True, encoding="utf-8", errors="replace",
        )
        if probe.returncode == 0:
            print(f"  pushed {image}")
            return full_ref
        time.sleep(10)
    print(f"  ERROR: {image} never appeared in {acr}.", file=sys.stderr)
    sys.exit(1)


def register(project_client, agent_name: str, image_ref: str) -> None:
    env = {"AZURE_AI_MODEL_DEPLOYMENT_NAME": DESK_MODEL_NAME}
    if SEARCH_ENDPOINT:
        env["AZURE_AI_SEARCH_ENDPOINT"] = SEARCH_ENDPOINT

    version = project_client.agents.create_version(
        agent_name=agent_name,
        definition=HostedAgentDefinition(
            image=image_ref,
            cpu="0.5",
            memory="1Gi",
            environment_variables=env,
            container_protocol_versions=[
                {"protocol": "responses", "version": RESPONSES_PROTOCOL_VERSION}
            ],
        ),
        description="Contoso Benefits regulatory change desk (scenario 05, synthetic data).",
    )
    print(f"  Registered {agent_name} v{getattr(version, 'version', '?')} on {DESK_MODEL_NAME}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and register the hosted analyst agents.")
    parser.add_argument("--only", choices=sorted(AGENTS), help="Process a single agent.")
    parser.add_argument("--skip-build", action="store_true", help="Re-register the last built image.")
    parser.add_argument("--image", help="With --skip-build --only: the image ref to register.")
    args = parser.parse_args()

    selected = [args.only] if args.only else list(AGENTS)
    project_client, _ = get_clients()

    print("=" * 70)
    print(f"Scenario 05 — hosted analyst agents ({len(selected)})")
    print("=" * 70)

    for folder in selected:
        agent_name, data_files = AGENTS[folder]
        print(f"\n--- {agent_name} ---")
        if args.skip_build:
            image_ref = args.image or ""
            if not image_ref:
                print("  --skip-build requires --image", file=sys.stderr)
                sys.exit(1)
        else:
            src = stage(folder, data_files)
            image_ref = acr_build(agent_name, src)
            print(f"  Built {image_ref}")
        register(project_client, agent_name, image_ref)

    print("\n" + "=" * 70)
    print("Visible under Foundry portal -> Operate -> Agents.")
    print("=" * 70)


if __name__ == "__main__":
    main()
