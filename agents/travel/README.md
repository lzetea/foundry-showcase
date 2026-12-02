# Use case 1 — Contoso Travel: one problem, four agent architectures

Contoso Travel is a fictional travel agency. Its concierge answers questions about bookable
flights, hotels and car rentals, and checks budgets. Scenarios 01–04 implement the **same
concierge** four ways, so you compare architectures rather than business logic: same data, same
questions, same governance scripts.

| # | Scenario | Hosting | What it shows |
|---|----------|---------|---------------|
| 01 | [Prompt agent](01_prompt_agent/README.md) | Foundry-managed | A declarative prompt agent grounded by Foundry IQ and web search, entirely server-side (works in the portal playground). |
| 02 | [LangGraph on ACA via AI Gateway](02_langgraph_aca/README.md) | Azure Container Apps + APIM | A bring-your-own LangGraph container fronted by APIM as an AI gateway and registered as a Foundry project connection. |
| 03 | [Multi-agent (Agent Framework)](03_multi_agent/README.md) | Azure Container Apps + APIM | A triage agent orchestrating flights, hotels and cars specialists plus a budget validator. |
| 04 | [Foundry hosted agent](04_hosted_agent/README.md) | Foundry-hosted container | The same kind of container, but Foundry builds and runs it with its own Entra agent identity: no ACA, no APIM, no keys. |

All four use the [Contoso Travel dataset](../../data/contoso-travel/) and the shared
[governance harness](../shared/): tracing, evaluation and red-teaming are implemented once and
targeted at each scenario by name.

## Run it

After the sandbox is provisioned and `.env` is hydrated (see the root
[Quick Start](../../README.md#quick-start)):

```powershell
python -m agents.travel.01_prompt_agent.create_and_invoke        # 01: create + smoke test
python -m agents.travel.02_langgraph_aca.deploy_and_register     # 02: build, deploy, register
python -m agents.travel.03_multi_agent.deploy_and_register       # 03: build, deploy, register
azd deploy contoso-travel-hosted                                 # 04: Foundry builds and hosts it

python -m agents.shared.trace    --scenario 02_langgraph_aca      # the same three scripts
python -m agents.shared.evaluate --scenario 02_langgraph_aca      # work for every scenario
python -m agents.shared.redteam  --scenario 01_prompt_agent
```

Each scenario README covers its architecture, teardown and caveats. The root README's
[per-scenario demo flow](../../README.md#per-scenario-demo-flow) walks through all four.
