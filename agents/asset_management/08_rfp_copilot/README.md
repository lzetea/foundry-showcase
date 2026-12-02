# Scenario 08 — Woodgrove RFP & DDQ Copilot (one agent in Teams, a governed team behind it)

The [Woodgrove Asset Management use case](../README.md). An RFP manager asks one agent in
**Microsoft Teams** to draft answers to a consultant's due-diligence questionnaire (DDQ). Behind
it, a **Foundry prompt agent** orchestrates enterprise knowledge, a system of record and two other
agents over open protocols:

| Step | Capability | Protocol / mechanism |
|---|---|---|
| ① | Ask in Teams (published Foundry agent) | Teams / M365 Copilot channel |
| ② | Approved content from **SharePoint** | **Foundry IQ** knowledge base (indexed SharePoint knowledge source) via MCP |
| ③ | Fund data & RFP workspace (existing REST API) | **MCP** — API Management exposes the REST API as an MCP server |
| ④ | Risk analytics from an external **LangChain** agent | **A2A v1.0**, routed through the Control Plane (AI gateway) proxy |
| ⑤ | Marketing-rule review by a **Compliance** agent | **A2A** to a Foundry agent with incoming A2A enabled |
| ⑥ | Save the draft | MCP write tool with **human approval** (approval card in Teams) |

Everything is traced to Application Insights and surfaced in **Foundry Control Plane**, and the
orchestrator versions are compared with **agent-target evaluations** (built-in agentic judges
plus two custom evaluators: marketing-rule compliance and factual accuracy).

![Architecture](../../../docs/images/architecture-rfp-copilot.png)

Editable source: [docs/architecture-rfp-copilot.drawio](../../../docs/architecture-rfp-copilot.drawio),
rendered with `python tools/diagrams/drawio2svg.py` (see the command in its docstring).

## What is real and what is mocked

| Component | Status |
|---|---|
| Foundry project, prompt agents, versions, Teams publishing, approvals | Real |
| Foundry IQ knowledge bases over SharePoint (two sites, read-only indexer app) | Real service; **fictional content** |
| APIM MCP server generated from the REST API (subscription key, rate limit) | Real |
| Fund data & RFP workspace API (FastAPI on Container Apps, SQLite drafts) | Real service; **synthetic data** |
| LangChain portfolio-analytics agent (A2A v1.0 + 0.3 compat) on Container Apps | Real; deterministic maths over synthetic returns |
| Control Plane custom-agent registration and A2A proxy (block/unblock) | Real |
| Tracing, evaluations, custom evaluators, red teaming | Real |
| Woodgrove Asset Management, affiliates, funds, people, policies, performance | **Fictional** — no real company data |

Woodgrove Asset Management is a fictional company. Benchmarks are synthetic series, not
index-provider data. The compliance policy is fictional and not legal advice.

## Layout

```
agents/asset_management/08_rfp_copilot/
├── config.py              # names, env, resource discovery (.env), project client
├── deploy.py              # stage → ACR build → infra/scenarios/rfp-copilot.bicep → smoke tests
├── knowledge_setup.py     # Foundry IQ: indexed SharePoint knowledge sources + KBs + MCP connections
├── connections.py         # MCP (APIM) and A2A (LangChain proxy, compliance agent) connections
├── create_agents.py       # compliance reviewer, orchestrator v1/v2, ESG specialist (live-build reference)
├── chat.py / runtime.py   # terminal chat with explicit write approvals (Teams fallback)
├── preflight.py           # read-only checks before a live demo
├── evaluate.py            # agent-target evaluations v1 vs v2, custom evaluators, red team
├── scenario.py            # adapter for agents/shared/{trace,evaluate,redteam}.py
├── RUNBOOK.md             # presenter flow, timings and fallbacks
├── instructions/          # orchestrator template (v1/v2), compliance reviewer, ESG specialist
├── funddata/              # synthetic data + performance/risk maths (shared by both services)
├── fund_api/              # FastAPI system of record, OpenAPI export for APIM
├── portfolio_analytics/   # LangChain agent + a2a-sdk server
└── sharepoint/            # docx rendering + SharePoint sites / indexer app provisioning
data/woodgrove-am/                                   # funds.json, returns_monthly.csv, eval_ddq.jsonl, sharepoint/*.md
infra/scenarios/rfp-copilot.bicep                    # standalone, incremental: project, RBAC, model, ACA apps, APIM MCP server
infra/scenarios/rfp-copilot/fund-api.openapi.json    # generated contract imported by APIM (kept in sync by a test)
infra/scenarios/rfp-copilot-fallback.bicep           # optional second-region Foundry account + project
```

## Setup (existing sandbox)

Prerequisites: the repository's sandbox foundation (`azd up`) with a Foundry account, AI Search,
APIM (v2 tier, linked as the Foundry AI gateway), Container Apps environment, ACR and App Insights;
an M365 tenant with SharePoint and Teams in the same Entra tenant. Use a dedicated virtual
environment for this scenario (it needs `azure-ai-projects>=2.7`, `a2a-sdk>=1.1`):

```powershell
python -m venv ..\.venvs\woodgrove-rfp ; ..\.venvs\woodgrove-rfp\Scripts\pip install -r agents\asset_management\08_rfp_copilot\requirements.txt
```

1. **Infrastructure** — `python -m agents.asset_management.08_rfp_copilot.deploy`
   Builds both images in ACR, deploys `infra/scenarios/rfp-copilot.bicep` (new project `woodgrove-rfp-demo`,
   `gpt-5.4-mini`, RBAC, two Container Apps, APIM REST→MCP server) and smoke-tests: a direct
   backend call must return **401** (the backend only trusts the gateway), MCP must list 10 tools.
2. **SharePoint** — `python -m agents.asset_management.08_rfp_copilot.sharepoint.setup`
   Creates two M365 group sites, a **read-only** indexer app (Sites.Read.All, Files.Read.All) and
   uploads the fictional documents with a delegated device-code sign-in (no app gets write access).
3. **Foundry IQ** — `python -m agents.asset_management.08_rfp_copilot.knowledge_setup` (waits for ingestion).
4. **Control Plane (portal)** — Operate → Register asset: the analytics agent URL, protocol **A2A**,
   card `/.well-known/agent-card.json`, OpenTelemetry id `woodgrove-analytics`, project
   `woodgrove-rfp-demo`. Put the generated proxy URL in `.env` as `WOODGROVE_ANALYTICS_A2A_URL` and re-run
   `python -m agents.asset_management.08_rfp_copilot.deploy --skip-build` so the agent card advertises the proxy.
5. **Connections** — `python -m agents.asset_management.08_rfp_copilot.connections`
6. **Agents** — `python -m agents.asset_management.08_rfp_copilot.create_agents --esg`, then
   `create_agents --only orchestrator --variant v1` and `--variant v2` (baseline, then production).
7. **Teams (portal)** — Agents → `woodgrove-rfp-assistant` → Publish → Teams and Microsoft 365 Copilot →
   *Just you*.
8. **Evaluations** — `python -m agents.asset_management.08_rfp_copilot.evaluate` (v1 vs v2) and `--redteam`.

Rehearse with `python -m agents.asset_management.08_rfp_copilot.chat`, and run
`python -m agents.asset_management.08_rfp_copilot.preflight` before presenting. The presenter
flow, timings and fallbacks are in [RUNBOOK.md](RUNBOOK.md).

The shared trace and red-team scripts target this scenario like any other; run them from the
scenario's virtual environment. Use `evaluate.py` above rather than the shared evaluation, which
asks the travel questions.

```powershell
python -m agents.shared.trace    --scenario 08_rfp_copilot
python -m agents.shared.redteam  --scenario 08_rfp_copilot
```

## Second-region fallback

If the primary Foundry account becomes unavailable in its region (for example, data-plane calls
fail while ARM reports the account healthy),
[infra/scenarios/rfp-copilot-fallback.bicep](../../../infra/scenarios/rfp-copilot-fallback.bicep)
adds a second Foundry account and project in another region (`eastus2` by default) and reuses
everything else: AI Search, Application Insights, APIM (MCP server, A2A proxy, `/openai`) and the
Container Apps.

1. Deploy it with `az deployment group create -g <rg> -f infra/scenarios/rfp-copilot-fallback.bicep`
   and its parameters (`accountName`, `searchServiceName`, `applicationInsightsName`,
   `applicationInsightsConnectionString`, `apimServiceName`, `userPrincipalId`). Don't give the
   account the `aif-` prefix: the primary scripts discover their account by that prefix.
2. Create a git-ignored overlay such as `.env.fallback` with `WOODGROVE_FOUNDRY_ACCOUNT_NAME`,
   `WOODGROVE_PROJECT_ENDPOINT` (the `projectEndpoint` output) and a `WOODGROVE_KNOWLEDGE_SUFFIX`
   such as `-fb`, so the knowledge sources and bases don't collide with the primary ones in the
   shared Search service.
3. Set `$env:WOODGROVE_ENV_OVERLAY=".env.fallback"` and re-run `knowledge_setup`, `connections`,
   `create_agents` and `preflight`. Values the scripts persist go to the overlay, not `.env`.
4. Point the APIM backend `foundry-openai` at the `openAiBackendUrl` output, so the LangChain
   agent's model calls reach the fallback account. Register the analytics agent in the fallback
   project's Control Plane, set the Container App variable `WOODGROVE_ANALYTICS_PUBLIC_URL` to the
   new proxy URL, and publish the fallback orchestrator to Teams under a different name.

To switch back, unset `WOODGROVE_ENV_OVERLAY`, then restore the APIM backend URL and the analytics
agent's public URL.

## Tests (no cloud calls)

```powershell
python -m pytest tests/test_rfp_data.py tests/test_rfp_fund_api.py tests/test_rfp_analytics_a2a.py tests/test_rfp_agents.py -q
```

They cover the analytics maths, the API (gateway key, idempotent drafts, OpenAPI contract in sync
with APIM), the A2A contract (agent card, auth, v1.0 and v0.3 JSON-RPC) and the instruction
templates (v1 has no compliance gate, v2 does).

## Known limits (demo defaults)

- Drafts live in SQLite inside one Container Apps replica; restarting the revision resets them.
- The analytics backend also accepts direct calls with its API key; production would restrict it
  to the gateway (network isolation or mTLS) and use Entra ID instead of shared keys.
- The SharePoint indexer app uses a client secret (90 days) stored in `.env`; production would use
  a federated credential and `Sites.Selected`.
- Remote (live, permission-trimmed) SharePoint retrieval needs the end user's token and an M365
  Copilot license, and user-delegated SharePoint retrieval does not work for agents published to
  Teams, hence the indexed knowledge source.
