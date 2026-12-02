"""Shared hosted-agent bootstrap. Staged into each analyst image at build time.

Every scenario 05 analyst is the same shape: a Foundry-hosted container running
one MAF ``Agent`` behind ``ResponsesHostServer``. Only the name, instructions
and tools differ.
"""

import os
from pathlib import Path

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer
from azure.identity import DefaultAzureCredential


def load_instructions() -> str:
    return (Path(__file__).resolve().parent / "instructions.md").read_text(encoding="utf-8")


def build_agent(name: str, instructions: str, tools: list | None = None) -> Agent:
    # FOUNDRY_PROJECT_ENDPOINT is injected by the hosting runtime; the fallback
    # is for running the image locally.
    project_endpoint = (
        os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
        or os.environ["AZURE_AI_PROJECT_ENDPOINT"]
    )
    client = FoundryChatClient(
        project_endpoint=project_endpoint,
        model=os.environ.get("AZURE_AI_MODEL_DEPLOYMENT_NAME", "gpt-5.4-nano"),
        credential=DefaultAzureCredential(),
    )
    return Agent(
        client=client,
        name=name,
        instructions=instructions,
        tools=tools or [],
        default_options={"store": False},
    )


def serve(name: str, tools: list | None = None) -> None:
    ResponsesHostServer(build_agent(name, load_instructions(), tools)).run()
