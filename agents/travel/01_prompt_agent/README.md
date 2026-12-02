# Scenario 01 — Prompt Agent (Foundry-managed)

The simplest way to build an agent on Microsoft Foundry — a declarative
`PromptAgentDefinition` (model + instructions + tools). Both of the agent's
tools run **server-side** in the Foundry Responses API, so any Foundry-managed
caller — the portal **playground**, evals, red-teaming, or our scripts — can
talk to it with no client-side glue. It grounds its answers on two sources:

| Source | Tool | Answers |
|--------|------|---------|
| **Foundry IQ knowledge base** | `knowledge_base_retrieve` (MCP tool → Azure AI Search agentic retrieval) | Everything about Contoso Travel: **bookable inventory** (flights/hotels/cars) **and** destination guides, seasons, tips, currency |
| **Live web** | `web_search` (Grounding with Bing) | "What's happening now?" — weather, advisories, events |

Both tools attach citation annotations to the answer.

> **Why no client-side function tools?** A `FunctionTool` runs in the *caller*,
> so the playground (a generic caller) can't execute it — one unanswered
> function call leaves the response with a pending tool call and **blocks every
> later turn** in that conversation. Keeping every tool server-side makes the
> agent behave uniformly everywhere. The inventory that used to sit behind
> `search_flights` / `search_hotels` / `search_car_rentals` now lives in the
> knowledge base (`flights.md` / `hotels.md` / `car_rentals.md` are indexed).

## Files

| File | Purpose |
|------|---------|
| `agent_def.py` | Agent definition (name, system prompt, server-side tool assembly) + `run_agent` and citation extraction |
| `knowledge_setup.py` | One-time, idempotent Foundry IQ bootstrap: builds the search index from `data/contoso-travel/md/`, creates the knowledge source + knowledge base, and creates the RemoteTool project connection |
| `create_and_invoke.py` | One-time bootstrap: ensures the knowledge base, creates the agent version, and runs a few test queries across both sources |
| `scenario.py` | Adapter consumed by the shared `trace` / `evaluate` / `redteam` scripts |
| `cleanup.py` | Delete the agent and the Foundry IQ knowledge base from Foundry |
| `instructions/concierge.md` | System prompt — tells the agent when to use each source and to cite |

## Prerequisites

Azure AI Search is provisioned by `azd up` (the `enableAiSearch` parameter
defaults to `true`) and `scripts/setup-env.ps1` hydrates
`AZURE_AI_SEARCH_ENDPOINT` into `.env`. The Foundry web search tool must be
enabled at the subscription level (it is by default). To toggle it:

```powershell
# Disable / re-enable web search for the whole subscription
az feature register   --namespace Microsoft.CognitiveServices --name OpenAI.BlockedTools.web_search
az feature unregister --namespace Microsoft.CognitiveServices --name OpenAI.BlockedTools.web_search
```

## Running

Build the Foundry IQ knowledge base once (idempotent — safe to re-run):

```powershell
cd demo-agent-observability
python -m agents.travel.01_prompt_agent.knowledge_setup
```

Bootstrap the agent (also ensures the knowledge base, then runs the demo queries):

```powershell
python -m agents.travel.01_prompt_agent.create_and_invoke
```

Then use the shared scripts with `--scenario 01_prompt_agent`:

```powershell
python -m agents.shared.trace    --scenario 01_prompt_agent
python -m agents.shared.evaluate --scenario 01_prompt_agent
python -m agents.shared.redteam  --scenario 01_prompt_agent
```

## Key concepts

- **PromptAgentDefinition** — declarative agent config: model, instructions, tools
- **Server-side tools** — both tools execute inside the Responses API, so the agent needs no caller-side dispatch loop and works in the playground
- **WebSearchTool** — server-side web grounding (Grounding with Bing) with `url_citation` annotations
- **MCPTool / Foundry IQ** — a knowledge base (Azure AI Search agentic retrieval) exposed to the agent as the `knowledge_base_retrieve` MCP tool through a RemoteTool project connection
- **Citations** — `extract_citations()` surfaces `url_citation` / `file_citation` annotations from web and knowledge answers

## How Foundry IQ is wired

`knowledge_setup.py` performs the full data-plane + control-plane setup:

1. **Index** — chunks `data/contoso-travel/md/*.md` and pushes them into the
   `contoso-travel-knowledge` search index (keyword + semantic ranking; no
   vectors, because the sandbox deploys no embedding model).
2. **Knowledge source** — a `SearchIndexKnowledgeSource` over that index.
3. **Knowledge base** — `contoso-travel-kb`, using extractive (minimal-reasoning)
   agentic retrieval so the agent reasons over the retrieved passages.
4. **Project connection** — a `RemoteTool` connection (`knowledge-base-connection`)
   that authenticates the MCP tool to Azure AI Search via the project's managed
   identity.

`agent_def.build_tools()` then attaches the `knowledge_base_retrieve` MCP tool
pointing at that knowledge base's MCP endpoint.
