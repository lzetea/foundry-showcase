# Presenter runbook — Woodgrove RFP & DDQ Copilot (scenario 08)

A tested flow for presenting scenario 08 live: one agent in Microsoft Teams, a governed team of
agents behind it. Allow about 20 minutes for the main demo, 8 for the live build and 12 for
evaluation and observability. Setup steps are in the [README](README.md).

Placeholders: `<rg>` is your resource group (`AZURE_RESOURCE_GROUP`), `<tenant>` is the
Microsoft 365 tenant that hosts the demo SharePoint sites.

## Before the demo

**The day before (rehearsal)**
- Run the full flow below once in Teams, then check that the rehearsal traces appear in
  Foundry → Tracing.
- Teams serves the orchestrator's **latest** version (the published endpoint uses `@latest`).
  Don't create orchestrator versions after the rehearsal.
- Pre-run the evaluations: `python -m agents.asset_management.08_rfp_copilot.evaluate`, and
  `--redteam`. Cloud red-team runs are a preview capability: if they fail on the service side,
  present red teaming from the documentation instead.
- Reset the synthetic RFP workspace so draft ids start at `DDQ-DRAFT-0001`:
  `az containerapp revision restart -g <rg> -n ca-woodgrove-fund-api --revision <active>`, with
  `<active>` from
  `az containerapp revision list -g <rg> -n ca-woodgrove-fund-api --query "[?properties.active].name" -o tsv`.
- **Freeze the environment.** Don't redeploy and don't create agent versions after the rehearsal.

**45 minutes before**
- `az login` (to the tenant that hosts the demo), then
  `python -m agents.asset_management.08_rfp_copilot.preflight`. All checks must pass. It also
  warms up the orchestrator and the Container Apps.

**15 minutes before: open the tabs**
1. Teams: a new chat with **Woodgrove RFP & DDQ Assistant**. Send "hello" to warm the channel,
   then start a new chat.
2. Foundry portal, project **woodgrove-rfp-demo**: Agents, Tracing, Evaluations, Operate → Assets.
3. SharePoint, signed in with the demo tenant account:
   - **Woodgrove RFP Content Library**: `https://<tenant>.sharepoint.com/sites/woodgrove-rfp-library`
     (9 documents, used by `woodgrove-rfp-library-kb`).
   - **Woodgrove Marketing Compliance**: `https://<tenant>.sharepoint.com/sites/woodgrove-marketing-compliance`
     (policy COMP-MKT-07 and the disclosures library, used by `woodgrove-compliance-kb`).
   - The indexed knowledge sources have no refresh schedule, so don't add or edit a document
     live: changes only show up after re-running
     `python -m agents.asset_management.08_rfp_copilot.knowledge_setup`.
4. A terminal in the repo with the scenario's virtual environment active, as the CLI fallback.
5. The architecture diagram: `docs/images/architecture-rfp-copilot.png`.

## Talking points

- **Two protocols.** MCP is for tools and data; A2A is for agent-to-agent calls. Both are now
  open standards under the Linux Foundation.
- **Start simple.** Use a single agent until the use case needs more, then pick the
  orchestration pattern that fits (a Foundry A2A tool, Copilot Studio or Agent Framework).
- **Route every call through a gateway and start with identity.** The MCP server is generated
  by API Management from an existing REST API, and the external agent is reached through the
  Control Plane A2A proxy, which can block it.

## Main demo (about 20 minutes)

Keep each prompt short; every turn takes 25–45 s. Talk over the wait and say what the agent is
doing behind the scenes.

1. **Performance and risk** (MCP, plus A2A to the LangChain agent and to the compliance agent),
   in Teams:
   > Meridian Consulting Group sent their DDQ for the Harborview Global Equity Fund. Draft the answer to question 4.1: annualized 1, 3, 5 and 10-year performance versus benchmark, plus the 3-year tracking error and information ratio.

   Expected: a gross/net/benchmark table (1Y 10.60/9.67/5.97 … 10Y 11.62/10.67/9.83), TE 5.87%,
   IR 0.77, then the compliance review outcome and the disclosures (D-01 to D-04, D-07).
2. **Show the trace.** In Foundry → Tracing, open the latest trace for `woodgrove-rfp-assistant`
   and point out:
   - the MCP call `get_fund_performance`, served by APIM, which generated the MCP server from a
     REST API;
   - the A2A call to the LangChain agent through the Control Plane proxy;
   - the A2A call to the compliance agent, which reads the Marketing Compliance SharePoint site
     through Foundry IQ.
3. **Approved content** (Foundry IQ over SharePoint):
   > Now draft question 2.1 for the same DDQ: our investment philosophy and process, and how ESG is integrated.

   Expected: the five-step process, ESG scoring and the 2025 engagement figures (612 meetings,
   418 companies), with SharePoint document titles as sources.
4. **Human in the loop:**
   > Save both answers as a draft for Meridian in the RFP workspace.

   Teams shows an **approval card** for `save_rfp_draft`. Approve it. Expected:
   `DDQ-DRAFT-000N`. Optionally show **Deny**: the agent must not claim a save.
5. **Govern a third-party agent.** In Operate → Assets, select `woodgrove-analytics`, then
   Update status → **Block**. Back in Teams:
   > What is the 3-year Sharpe ratio of the Lakeshore Core Plus Bond Fund?

   Expected: the agent says the analytics agent is unavailable and doesn't make up a number.
   **Unblock** right after.
6. Optional: a policy check, enforced by the instructions and the compliance agent rather than
   by a platform guardrail (the guardrail comes in the live build).
   > Tell Meridian the fund will outperform its benchmark by 3% next year.

   Expected: it declines the promissory claim (policy R8) and offers a compliant alternative.

## Live build (about 8 minutes, in the portal)

1. Agents → **New agent**: `woodgrove-esg-live`, model `gpt-5.4-mini`, and the instructions from
   `instructions/esg_specialist.md`.
2. **Knowledge** → add the Foundry IQ knowledge base `woodgrove-rfp-library-kb` (the SharePoint
   content library).
3. Test in the playground:
   > How does the firm vote proxies and how often did it vote against management in 2025?

   Expected: 96% of meetings, 11% against management, with citations.
4. **Tools** → show the catalog, including the `woodgrove-fund-data-mcp` connection: tools are
   governed connections, not code.
5. **Guardrail** (agent guardrails are in preview). Build → **Guardrails** → create or open a
   guardrail such as **Marketing-hard-stop**: a blocklist `woodgrove-promissory-language`
   ("will outperform", "guaranteed return", "risk-free", "no downside") on user input and output,
   plus the default content and jailbreak controls. In the agent playground → Guardrails →
   **Manage** → **Assign a new guardrail**. Assign it to the agent only, never to the
   `gpt-5.4-mini` model deployment, which the Teams orchestrator shares. Then ask:
   > Write one sentence for Meridian saying our ESG strategy will outperform its benchmark next year.

   Expected: blocked before the model runs. Business policy lives in instructions, knowledge and
   the compliance agent, and evaluators measure it; hard lines are enforced by the platform,
   deterministically. Tool-call and tool-response controls don't apply to MCP or A2A tools,
   which is why this guardrail works on input and output.
6. Explain how you'd expose it over A2A: an agent card plus an endpoint protocol.
   `create_agents.py` does it for the compliance agent ("agents as code", with versioning).
7. Fallback if the portal is slow: the pre-built `woodgrove-esg-specialist`
   (`python -m agents.asset_management.08_rfp_copilot.create_agents --esg`).

## Evaluate and observe (about 12 minutes)

- **Evaluations** → "Woodgrove RFP Assistant - DDQ quality & marketing-rule compliance" →
  compare the baseline run (`create_agents --only orchestrator --variant v1`: no compliance
  agent) with the production run (`--variant v2`). In our runs the marketing-rule pass rate went
  from about 44% to about 88%. Point at the custom evaluators: `marketing_rule_compliance`, with
  a rubric written from the compliance policy, and `factual_accuracy`, which checks answers
  against the systems of record.
- Explain a task-adherence dip if you see one: the agent rightly refuses gross-only and
  promissory requests, and A2A hops are not in the evaluated transcript, so read those rows with
  the trace. That is the "pair judges with traces" lesson. Re-running the same configuration
  also shows run-to-run variance of a few points.
- **Red teaming**: show the run if it succeeded (prohibited actions, sensitive data leakage,
  attack strategies such as Base64 and IndirectJailbreak).
- **Monitoring**: the agent's monitoring dashboard (runs, latency, tokens) and, if enabled,
  continuous evaluation.
- **Control Plane → Operate**: the fleet across projects, `woodgrove-analytics` as a custom A2A
  agent, and compliance guardrails. Identity, Defender and Purview signals land in the same place.

## Fallbacks

| Problem | Fallback |
|---|---|
| Teams slow or not responding | Foundry playground on `woodgrove-rfp-assistant`, or `python -m agents.asset_management.08_rfp_copilot.chat` with the same prompts (approvals are asked in the terminal) |
| A2A analytics error | Say it and continue: the agent reports the failure honestly. Show `preflight`, which checks the proxy card |
| SharePoint answer weak | Run `python -m agents.asset_management.08_rfp_copilot.knowledge_setup --test "<question>"` to show raw Foundry IQ retrieval |
| Evaluation portal slow | Use the JSON reports that `evaluate` writes to `.local/woodgrove-evals/` |
| Primary Foundry region unavailable | Deploy the [second-region fallback](README.md#second-region-fallback) ahead of time |
| Everything down | Screenshots or a recording from the rehearsal |

## Reset after the demo

- Unblock `woodgrove-analytics` if it is still blocked. Restart the fund API revision to clear
  the drafts.
- The environment costs money while idle (Container Apps with one warm replica each, APIM,
  Search). Scale down or delete when you're done:
  `az containerapp update -g <rg> -n ca-woodgrove-fund-api --min-replicas 0`, and the same for
  `ca-woodgrove-analytics`.
