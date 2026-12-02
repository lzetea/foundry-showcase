# Use case 2 — Contoso Benefits: agents across the back office

Contoso Benefits is a fictional operator of employee meal and benefit vouchers in eight markets.
Three demos show agents in different parts of its business, each with a different Foundry
pattern. All company data is synthetic.

| # | Demo | Pattern | What it shows |
|---|------|---------|---------------|
| 05 | [Regulatory Change Desk](05_workflow/README.md) | Agent Framework **workflow graph** on Azure Container Apps, five Foundry **hosted agents** | A declared graph instead of an LLM-chosen route: fan-out to three analysts, deterministic scoring, a **human approval gate** and a conditional branch, streamed live to a web UI. |
| 06 | [L1 Support in Teams](06_l1_support/README.md) | Native Foundry prompt agent published to **Teams**, server-side MCP tools | Spanish/Portuguese/English IT support with cited runbooks, mock incidents and approval-gated mock tickets; optional **Work IQ** recognition of the signed-in user. |
| 07 | [The time-stealer](07_service_review/README.md) | Native Foundry prompt agent published to **Teams**, deterministic tools | Monthly service KPIs computed exactly from raw counters, a downloadable review pack and an approval-gated, **simulated** distribution. |

![Regulatory Change Desk architecture](../../docs/images/regulatory-desk.png)

## Shared pieces

- [`tools/`](tools/README.md): the authenticated MCP mock tool service behind 06 and 07
  (synthetic directory, incidents, tickets, KPIs and distribution). It runs locally or on
  Container Apps via the standalone
  [benefits-tools.bicep](../../infra/scenarios/benefits-tools.bicep). Its README covers setup,
  Teams publishing and what is real versus mocked.
- [`common.py`](common.py): the prompt-agent lifecycle for 06 and 07 (MCP approvals, Work IQ,
  knowledge mode, multi-turn chat).
- [`data/contoso-benefits/`](../../data/contoso-benefits/): the regulatory desk's signals,
  exposure figures and knowledge documents, plus the support and service-review fixtures.

## Run it

```powershell
# 05 — knowledge base, hosted agents, RBAC, then the desk app (details in 05_workflow/README.md)
python -m agents.benefits.05_workflow.knowledge_setup
python -m agents.benefits.05_workflow.deploy_agents
python -m agents.benefits.05_workflow.grant_agent_access
python -m agents.benefits.05_workflow.deploy_and_register
python -m agents.benefits.05_workflow.run_local --serve          # or run the desk UI locally

# 06 / 07 — tool service, knowledge and connection, then the agents (details in tools/README.md)
python -m agents.benefits.tools.deploy --confirm
python -m agents.benefits.tools.setup
python -m agents.benefits.06_l1_support.create_and_invoke --chat
python -m agents.benefits.07_service_review.create_and_invoke --chat
```

Local tests need no cloud credentials:

```powershell
python -m pytest tests -q -k "benefits or workflow"
```
