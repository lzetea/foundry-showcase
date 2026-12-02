"""Adapter for the shared trace / evaluate / redteam scripts (scenario 08).

Targets the latest version of the Woodgrove RFP & DDQ Assistant in the dedicated
``woodgrove-rfp-demo`` project. Read-only: never creates agent versions. Writes that
need approval raise instead of being auto-approved.
"""

from agents.shared.registry import AgentHandle

from .config import ORCHESTRATOR_NAME, get_project_client
from .runtime import latest_version, run_turn


def build_handle() -> AgentHandle:
    project = get_project_client()
    client = project.get_openai_client()
    version = latest_version(project, ORCHESTRATOR_NAME)

    def invoke(query: str) -> str:
        return run_turn(client, ORCHESTRATOR_NAME, version, query)[0]

    return AgentHandle(scenario="08_rfp_copilot", name=ORCHESTRATOR_NAME, version=version, invoke=invoke)
