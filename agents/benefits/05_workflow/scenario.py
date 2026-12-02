"""Scenario adapter for the regulatory change desk workflow on ACA.

Like scenarios 02 / 03, the agent's asset identity in Foundry is the project
connection created by ``deploy_and_register.py``. The shared scripts only need a
``(str) -> str`` callable, so ``invoke`` posts to the APIM ``/agents/workflow``
route, which the container answers from its ``/responses`` shim with the human
approval gate auto-approved.
"""

from __future__ import annotations

import time

from agents.shared.aca_connection import apim_agents_client, current_revision
from agents.shared.config import MAF_MODEL_NAME
from agents.shared.registry import AgentHandle

AGENT_NAME = "contoso-desk-workflow"
CONTAINER_APP_NAME = "ca-workflow-agent"
CONNECTION_NAME = "contoso-desk-workflow-endpoint"
APIM_SUBROUTE = "workflow"

# A scaled-to-zero revision answers the first request with an empty envelope;
# retry through the cold start rather than crashing on response.output_text.
_MAX_ATTEMPTS = 8


def build_handle() -> AgentHandle:
    client = apim_agents_client(APIM_SUBROUTE)
    version = current_revision(CONTAINER_APP_NAME)

    def invoke(query: str) -> str:
        last = "no response"
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                response = client.responses.create(input=query, model=MAF_MODEL_NAME)
                if getattr(response, "output", None):
                    text = response.output_text
                    if text:
                        return text
                last = "empty output (cold start / error envelope)"
            except Exception as exc:  # noqa: BLE001 - surface + retry transient failures
                last = repr(exc)
            time.sleep(min(3 * attempt, 20))
        return f"[no response after {_MAX_ATTEMPTS} attempts: {last}]"

    return AgentHandle(
        scenario="05_workflow",
        name=AGENT_NAME,
        version=version,
        invoke=invoke,
    )
