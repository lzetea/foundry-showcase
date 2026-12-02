# Scenario 05 — Regulatory Change Desk (MAF workflow)

Part of the [Contoso Benefits use case](../README.md). A **Microsoft Agent
Framework `WorkflowBuilder` graph** on Azure Container Apps, fronted by the same
APIM AI Gateway as scenarios 02 and 03.

Where scenario 03 lets an LLM decide which specialists to call, here the
topology is declared in code — typed executors, typed edges, a deterministic
scoring step, a human approval gate, and a conditional branch:

```
intake  ──▶  rules_analyst      ─┐
        ├─▶  exposure_analyst    ├─▶  assessor  ──▶  approval_gate  ─┬─▶  escalation_writer
        └─▶  precedent_analyst  ─┘   (severity)     (request_info)   └─▶  brief_writer
        └──── fan-out ────┘   └── fan-in ──┘                          └── switch-case ──┘
```

## Architecture

![Regulatory Change Desk architecture](../../../docs/images/regulatory-desk.png)

Editable source: [docs/regulatory-desk.drawio](../../../docs/regulatory-desk.drawio), rendered
and layout-checked with `python tools/diagrams/drawio2svg_lint.py`. The SVG and PNG are
generated from the `.drawio`; do not edit the images by hand.

How to read it:

- **No orchestrator agent.** The orchestrator is the workflow itself: a graph declared
  in code and run by the Agent Framework runtime inside the web app's process. The web
  app starts a run, streams its events to the browser and resumes it with the
  compliance lead's decision. The five agents are workers that the graph calls; none of
  them chooses the next step.
- The desk app runs on **Azure Container Apps**. The five analysts and writers are
  **Foundry hosted agents**, called over the Responses API with the app's
  managed-identity token. All five use one `gpt-5.4-mini` deployment.
- **Least privilege per agent:** only the rules and precedent analysts hold
  `Search Index Data Reader` on the knowledge index (`grant_agent_access.py`). The
  exposure analyst reads a CSV bundled into its own image, and the writers have no data role.
- The compliance lead uses the web UI, where the run pauses at the approval gate.
  **Scripted runs** (trace, evaluate) go through the APIM `/agents/workflow` route to the
  `/responses` shim, where the gate is auto-approved.
- The workflow spans and the agents' traces both go to **Application Insights** as
  separate traces (see [Following a run](#following-a-run)).

## The scenario

Contoso Benefits is a fictional employee meal- and benefit-voucher operator
running eight markets. Its economics depend on regulation: prefunding rules
create the float, digital mandates drive platform cost, fee caps set merchant
margin. A regulatory signal lands in one market and someone has to decide,
quickly, whether it threatens the P&L.

The graph does that in one pass:

| Node | Kind | What it does |
|------|------|--------------|
| `intake` | code executor | Resolves free text to a row in `signals.csv` and emits a typed `RegulatorySignal`. |
| `rules_analyst` | agent + `search_knowledge` | What actually changes: scheme, obligation, whether it is binding. |
| `exposure_analyst` | agent + `lookup_exposure` | What it is worth: benefit volume, float balance, float revenue, network size. |
| `precedent_analyst` | agent + `search_knowledge` | The closest prior episode and its recorded volume impact. |
| `assessor` | code executor | Scores severity **deterministically** from the CSV figures, not the agents' prose. |
| `approval_gate` | `ctx.request_info` | Pauses. A compliance lead approves or rejects. |
| `escalation_writer` | agent | Board-facing escalation memo. Reached only when severity is High **and** approved. |
| `brief_writer` | agent | Short internal watch note. Every other path. |

Severity is scored on float share of country revenue, absolute float balance,
how binding the signal is, and the precedent's recorded impact. Brazil,
Romania and France come out High; Czechia, Belgium, Italy and Spain come out
Low. Two inputs, two visibly different paths through the graph.

France is the headline story: a decree published in the Official Journal
that raises the daily cap, widens usage and phases out paper. Because it is
enacted it scores 5 (High), reaches the approval gate and produces the
escalation memo; as a draft it would score 4 (Medium) and end in a watch note.
A test pins this.

> The operator figures and the signals are synthetic. The scheme names and
> mechanics (Brazil PAT, France Titre-Restaurant, Belgium e-vouchers, Italy
> Buoni Pasto, Romania indexation) follow real market structures.
>
> The UI, the document viewer, the agents' prompts and the knowledge documents
> all say Contoso Benefits, with a banner stating that the company is fictional
> and the data synthetic. The Foundry agents, workflow, connection, image and
> knowledge index use the `contoso-desk-*` prefix.

## Following a run

**In the browser.** The container serves a UI on its own ingress that streams
every workflow event over SSE: nodes light up as they are invoked, the three
analysts fire in parallel, the run stops at the approval card, and the branch
it takes after your decision is visible in the graph. Each step carries the IQ
layer it plays in the story (Web IQ / Foundry IQ / Fabric IQ / Human), with a
tooltip stating what actually runs behind it, and an agent-time clock pauses
while the workflow waits for the human decision.

```powershell
python -m agents.benefits.05_workflow.run_local --serve        # http://localhost:8088
```

**In Application Insights.** The container calls `configure_azure_monitor` at
startup, so the whole graph reaches the project's Application Insights
resource. Open **Search** (transaction search), look up `workflow.run` and open
the end-to-end view; the trace id shown in the UI's run header is its
operation id:

| Span | What it tells you |
|------|-------------------|
| `workflow.run` | The whole run, with `workflow.name` and `workflow.id`. |
| `executor.process {id}` | One per node. The fan-out shows as three overlapping spans. |
| `edge_group.process {type}` | One per hop, with `edge_group.delivery_status` — this is where you see the switch-case drop the branch that was not taken (`dropped condition false`). |

**In the Foundry portal.** Each hosted agent's own runs (`invoke_agent`,
`execute_tool`, `chat`) appear under **Agents** → the agent → **Traces**. They
are separate traces from `workflow.run`: the workflow does not propagate trace
context to the hosted agents, and the portal has no project-level view of the
workflow spans.

**In the terminal.**

```powershell
python -m agents.benefits.05_workflow.run_local --signal BR                    # prompts at the gate
python -m agents.benefits.05_workflow.run_local --signal CZ --decision reject
python -m agents.benefits.05_workflow.run_local --signal BR --trace azure-monitor
```

## Deploy

Run once, in this order, after `azd up` and `setup-env.ps1`:

```powershell
python -m agents.benefits.05_workflow.knowledge_setup       # Foundry IQ knowledge base over data/contoso-benefits/md
python -m agents.benefits.05_workflow.deploy_agents         # build + register the five hosted agents
python -m agents.benefits.05_workflow.grant_agent_access    # per-agent least-privilege Search access
python -m agents.benefits.05_workflow.deploy_and_register   # desk app on ACA + APIM route + Foundry connection
```

The last step stages the dataset into the build context, cloud-builds in ACR,
rolls a new `ca-workflow-agent` revision with the APIM and App Insights wiring,
registers the endpoint as a Foundry project connection, and smoke-tests it. The
interactive UI URL is printed at the end.

Then the shared governance scripts work as they do for every other scenario:

```powershell
python -m agents.shared.trace    --scenario 05_workflow
python -m agents.shared.evaluate --scenario 05_workflow
```

## Two surfaces, on purpose

The container runs one FastAPI app with two entry points:

- **`POST /responses`** — a minimal OpenAI Responses shim that runs the graph
  end to end with the gate **auto-approved**. This is what APIM fronts and what
  `scenario.py`, `trace.py` and `evaluate.py` call, because those must never
  block waiting for a human.
- **`POST /api/runs` + SSE** — the interactive path that actually pauses.

The Responses host from `azure-ai-agentserver` is deliberately not used: it
cannot serialise the request-info pause this workflow depends on. That is the
same limitation that pushed scenario 03 away from `HandoffBuilder`.

APIM fronts `/responses` only. The SSE stream goes straight to the container's
ingress — model calls still route through the APIM `/openai` gateway, so token
limits, metrics and the circuit breaker are unaffected.

## Notes for anyone editing this

- **No `from __future__ import annotations` in `workflow_app.py`.** MAF resolves
  `@handler` and `@response_handler` signatures at decoration time and rejects
  string annotations.
- **Use `OpenAIChatCompletionClient`, not `OpenAIChatClient`.** The latter
  targets the Responses API; the APIM `/openai` API is imported from the stable
  Azure OpenAI inference spec, which has no `/responses` operation → 404.
- **`WorkflowEvent.source_executor_id` raises** when read on an event type that
  does not have it, so `getattr(ev, name, None)` does not protect you.
- This scenario pins **`agent-framework-core==1.1.0`** in its own
  `src/requirements.txt`. Scenario 03 stays on its `1.0.0b*` set; do not try to
  align the two.
- The image installs with **`src/constraints.txt`**: the exact package set of
  the last build that ran successfully (7 Sep 2026). Without it, a rebuild can
  pull a newer OpenTelemetry release that crashes the exporter at startup.
  Regenerate it deliberately from a verified build, never implicitly. The five
  hosted agents do the same with **`hosted/_common/constraints.txt`** (their
  `requirements.txt` floats and allows pre-releases).
- The hosted agents run on **`gpt-5.4-mini`** (`DESK_MODEL_DEPLOYMENT_NAME`),
  not the nano model scenario 03 uses: their prose is shown verbatim and nano
  misread numeric comparisons. Thresholds belong to the code assessor, so the
  exposure analyst reports figures and gives no materiality verdict.
- After changing documents under `data/contoso-benefits/md`, run
  `python -m agents.benefits.05_workflow.knowledge_setup`. Uploads only upsert, so it
  also deletes chunks of documents that no longer exist. `stage_data()` clears
  `src/data` for the same reason.
