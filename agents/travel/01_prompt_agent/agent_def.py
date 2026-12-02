"""
Shared agent definition for the Contoso Travel prompt agent.

Lifecycle rules for this scenario:

* ``create_and_invoke.py`` is the **only** script that bumps the agent
  version (via :func:`get_or_create_agent`).
* Every other script (``scenario.py`` used by trace/evaluate/redteam) reuses
  the latest existing version via :func:`get_latest_agent` and never mutates
  server state, so re-running the shared scripts doesn't spam new versions.
* ``cleanup.py`` removes the agent and all its versions.
"""

from __future__ import annotations

from pathlib import Path

from azure.ai.projects.models import PromptAgentDefinition, WebSearchTool

from agents.shared.config import SEARCH_ENDPOINT

from .knowledge_setup import build_knowledge_tool

AGENT_NAME = "contoso-travel-prompt-agent"

# Server-side tools (web search, knowledge base) can make a single Responses
# call take one to two minutes on a reasoning model, so give the client a
# generous timeout - the default is too short and surfaces as a 408.
RESPONSE_TIMEOUT_SECONDS = 180

# Instructions live in versioned, ASCII-only Markdown so they can be diffed,
# A/B-tested, and fed to the Foundry prompt optimizer without mojibake.
_INSTRUCTIONS_DIR = Path(__file__).resolve().parent / "instructions"
SYSTEM_PROMPT = (_INSTRUCTIONS_DIR / "concierge.md").read_text(encoding="utf-8")

# Both of this agent's tools run **server-side** inside the Foundry Responses
# API, so a Foundry-managed caller (the portal playground, evals, red-teaming)
# can invoke the agent with no client-side glue:
#   * web search - real-time public web grounding (Grounding with Bing), with
#     ``url_citation`` annotations (live weather, advisories, events).
#   * Foundry IQ - agentic retrieval over the Contoso Travel knowledge base
#     (bookable inventory + destination guides), with source citations.
# Client-side FunctionTools are intentionally NOT used: the playground cannot
# execute them, and one unanswered function call blocks the whole conversation.
WEB_SEARCH_TOOL = WebSearchTool(search_context_size="medium")


def build_tools() -> list:
    """Assemble the agent's server-side tools: web search + Foundry IQ knowledge.

    The Foundry IQ knowledge-base tool is included whenever Azure AI Search is
    configured (``AZURE_AI_SEARCH_ENDPOINT``). Run ``knowledge_setup.py`` once
    after ``azd up`` so the knowledge base and its project connection exist
    before the agent is invoked.
    """
    tools = [WEB_SEARCH_TOOL]
    if SEARCH_ENDPOINT:
        tools.append(build_knowledge_tool(SEARCH_ENDPOINT))
    return tools


def get_definition(model_name: str) -> PromptAgentDefinition:
    """Return the PromptAgentDefinition for agent creation."""
    return PromptAgentDefinition(
        model=model_name,
        instructions=SYSTEM_PROMPT,
        tools=build_tools(),
    )


def get_or_create_agent(project_client, model_name: str):
    """Create a **new** version of the agent. Use from bootstrap scripts only."""
    return project_client.agents.create_version(
        agent_name=AGENT_NAME,
        definition=get_definition(model_name),
    )


def get_latest_agent(project_client, model_name: str):
    """Return the latest existing version, creating one on first use.

    Safe to call from the shared trace/evaluate/redteam scripts: it will not
    bump the version unless the agent doesn't exist at all yet.
    """
    try:
        versions = list(project_client.agents.list_versions(agent_name=AGENT_NAME))
    except Exception:
        versions = []
    if versions:
        # The service returns versions in creation order; the newest is last.
        return versions[-1]
    return get_or_create_agent(project_client, model_name)


def extract_citations(response) -> list[tuple[str, str]]:
    """Return ``(title, url)`` pairs from citation annotations on a response.

    Both the web search tool and the Foundry IQ knowledge base tool run
    server-side and attach citation annotations to the assistant message. This
    walks the output message parts and collects any annotation whose type ends
    in ``citation`` (``url_citation``, ``file_citation``, ...).
    """
    citations: list[tuple[str, str]] = []
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", None) or []:
            for ann in getattr(part, "annotations", None) or []:
                atype = getattr(ann, "type", "") or ""
                if not atype.endswith("citation"):
                    continue
                url = getattr(ann, "url", "") or ""
                title = (
                    getattr(ann, "title", "")
                    or getattr(ann, "filename", "")
                    or url
                    or atype
                )
                if (title, url) not in citations:
                    citations.append((title, url))
    return citations


def run_agent(
    openai_client,
    agent_name: str,
    conversation_id: str,
    query: str,
    *,
    verbose: bool = False,
) -> str:
    """Send one user turn to the agent and return its ``output_text``.

    Both of the agent's tools (web search, Foundry IQ) run server-side, so the
    caller just makes the request and reads the grounded answer - there are no
    client-side tool calls to dispatch. Shared by ``create_and_invoke.py``
    (``verbose=True``) and ``scenario.py`` (silent).
    """
    client = openai_client.with_options(timeout=RESPONSE_TIMEOUT_SECONDS)
    response = client.responses.create(
        conversation=conversation_id,
        extra_body={
            "agent_reference": {"name": agent_name, "type": "agent_reference"},
        },
        input=query,
    )
    if verbose:
        if response.usage is not None:
            print(f"  Tokens: {response.usage}")
        for title, url in extract_citations(response):
            print(f"  [cite] {title} -> {url}" if url else f"  [cite] {title}")
    return response.output_text or ""
