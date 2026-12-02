# Contoso Benefits demos - shared synthetic tool service

Two **native Foundry prompt agents**, published to Microsoft 365/Teams through
Foundry's publishing flow, share this backend:

- [06 - L1 support](../06_l1_support/README.md)
- [07 - The time-stealer](../07_service_review/README.md)

The [05 - Regulatory Change Desk](../05_workflow/README.md) does not use this
service, and deploying it does not modify or republish any other agent.

## What is real, and what is mocked

| Component | Implementation |
| --- | --- |
| Conversation and model | Real Foundry prompt agents, using the repository's configured project/model. Native Teams/M365 publishing is a separate explicit step. |
| Enterprise knowledge | By default, real Foundry IQ retrieval over **synthetic** runbooks, a synthetic review template and synthetic SLA rules. Separate indexes/knowledge bases avoid changing scenario 01. |
| Work IQ employee context | Two modes. **Default:** mock persona directory; the presenter names a fictional employee, and the agent never claims to recognise the caller. **Work IQ mode (preview, opt-in):** the L1 agent calls the real Work IQ tool on behalf of the signed-in Teams user, reads their Microsoft 365 profile (name, job title, department, country) and maps their account to a synthetic persona for device context. See [Work IQ identity mode](#work-iq-identity-mode-preview). |
| Confluence | Fictional, versioned runbooks with working links to synthetic source documents; no Confluence connector. |
| Fabric IQ | Deterministic Python calculations over synthetic operational counters. No Fabric capacity, semantic model or data-agent call is claimed. |
| ServiceNow | SQLite-backed mock drafts/tickets. A platform approval gate precedes creation. Ticket numbers start with `MOCK-INC-`. |
| Teams/Outlook distribution | Persistent **simulated** receipt and fictional recipients. `delivered: false`; nothing is posted or emailed to recipients. The real Teams conversation can display the pack link. |
| APIM | Optional dedicated `/contoso-demo` API on the existing gateway, forwarding authenticated tool traffic. Existing scenario APIs are untouched. Without it, tool calls go directly to ACA. |
| Observability | Real Foundry model/MCP spans and optional Azure Monitor tool spans. Do not claim a single cross-service trace without verifying propagation in the deployed environment. |
| Content filtering | Whatever is configured on the existing model deployment. This change does not create or certify new safety policies. |

**All business records and policy content are fictional.** Do not replace them
with real employee data or company documents. Reporting effort and time saved
remain unknown: a savings claim needs a baseline supplied by the process owner,
not an estimate.

## Local validation, no cloud credentials

Use the repository's Python environment. The MCP service has its own
[requirements](requirements.txt), independent of the older scenario 03/05
framework pins.

```powershell
python -m pip install -r agents\benefits\tools\requirements.txt
python -m pytest tests\test_benefits_store.py tests\test_benefits_agents.py tests\test_benefits_support.py tests\test_benefits_service_review.py tests\test_benefits_tools.py tests\test_benefits_setup.py tests\test_benefits_process.py -q
```

Copy the relevant settings from [`.env.sample`](../../../.env.sample) into the
git-ignored `.env`. Set `CONTOSO_MOCK_API_KEY` to a random token of at least 32
characters; never paste it into chat, source code or an agent definition.

```powershell
python -m agents.benefits.tools.server --host 127.0.0.1 --port 8091
```

- Health: `http://127.0.0.1:8091/healthz`
- MCP: `http://127.0.0.1:8091/mcp`, with `Authorization: Bearer <local token>`.
- Synthetic knowledge pages and UUID-addressed report downloads are intentionally
  readable without the tool token. They contain **only synthetic data**.
- Default database: `.local/contoso-demo.sqlite3`. It survives local process
  restarts. Deleting it resets the rehearsal; never delete the whole workspace.

This is an **MCP server**, not a Responses API agent host. Debug its Python
entrypoint directly; the Foundry Agent Inspector is not a substitute for an
MCP client.

## Host the tools in the existing demo environment

The new agents use **server-side MCP tools**, not Python `FunctionTool`
callbacks: Teams and the Foundry playground cannot execute a laptop-side
function loop.

Set these existing-resource identifiers in `.env`:

- `ACR_NAME`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`
- `CONTOSO_ACA_ENVIRONMENT_NAME`
- `CONTOSO_ACR_IDENTITY_RESOURCE_ID`: an existing user-assigned managed identity
  with `AcrPull` on this registry
- `CONTOSO_APIM_SERVICE_NAME`: optional existing APIM service in the same group.
  Set it to route the tool traffic through the AI gateway.
- `TELEMETRY_CONNECTION_STRING`: existing Application Insights, if available
- `CONTOSO_MOCK_API_KEY`: the same random secret used by the service/connection

Inspect the [standalone Bicep template](../../../infra/scenarios/benefits-tools.bicep) first.
This is **not** a redeployment of the foundation. It creates/updates only
`ca-contoso-demo-tools` and, if requested, its dedicated APIM API/operations.
Running it incurs normal ACA/ACR costs.

```powershell
# Optional: inspect the allowlisted build context without any Azure operation.
python -m agents.benefits.tools.deploy --stage-only .local\contoso-build

# Explicit deployment authorization. Requires your existing Azure CLI login.
python -m agents.benefits.tools.deploy --confirm
```

The deploy command stages only its runtime and two synthetic JSON fixtures,
not `.env`, the workspace, other agents or local state. The access token is
passed as a secure ARM parameter through a temporary file, never as a command
line literal. No secret is printed. The temporary file is removed afterward.

Copy the printed base URL into `CONTOSO_MOCK_BASE_URL` (**without** `/mcp`).
Foundry cannot reach `localhost`.

The deployment pins one warm replica. Its SQLite state is **replica-local**:
replacing the replica/revision loses demo tickets and report links. Rehearse
after the final deployment and do not redeploy during the demo. For durable or
multi-replica use, replace this store with a managed database before scaling;
this is intentionally not a production ticketing system.

## Configure knowledge and the authenticated connection

Default: `CONTOSO_KNOWLEDGE_MODE=foundry-iq`.

```powershell
python -m agents.benefits.tools.setup
```

This command:

1. Checks the deployed health endpoint, bearer authentication and exact MCP catalog.
2. Creates/updates the `contoso-demo-tools` RemoteTool connection with the bearer
   token stored as a credential, not in prompts or agent definitions.
3. Indexes the two synthetic corpora in the existing Search service, creates
   two knowledge sources/bases, and configures their managed-identity
   RemoteTool connections.

Required: Search schema/data-write permissions for the setup identity, and
Search read/retrieval permissions for the runtime identity. After publishing,
check the **published application's identity** as well; do not assume project
identity permissions automatically carry over.

For a deliberately degraded rehearsal, set `CONTOSO_KNOWLEDGE_MODE=mock`
**before setup and agent creation**. The agent explicitly labels local
retrieval as a mock; it is not shown as real Foundry IQ.

## Create and publish the two agents

```powershell
python -m agents.benefits.06_l1_support.create_and_invoke --chat
python -m agents.benefits.07_service_review.create_and_invoke --chat
```

Each command creates one version and can run a multi-turn rehearsal. Use
`--create-only` to skip invocation. Shared trace/eval adapters reuse an
existing version and **never create versions as a side effect**.

In Foundry, for **each new agent**:

1. Test the selected version, including citations, mock ticket/report writes,
   approval and denial. Verify tool calls after the knowledge setup.
2. Select **Publish > Teams and Microsoft 365 Copilot > Just you** for a
   presenter-only rehearsal. Do not select tenant-wide publication unless
   tenant/admin approval is intended.
3. Pin the tested version and install/open it in Teams. The portal creates or
   configures the channel resources and Teams package; no separate custom bot
   stack is required here.
4. Verify the **published** agent again. Permission to chat with another agent
   does not grant access to these new resources.

Publishing requires Foundry User access on the project plus permission to
create/configure Azure Bot Service resources. A `403` from Foundry is a hard
publishing blocker, not a reason to disable authentication. Ask the project
owner to grant the intended identity access or use the already-authorized
presenter session.

See [Microsoft's publishing guide](https://learn.microsoft.com/azure/foundry/agents/how-to/publish-copilot).
Private-network projects require the documented REST publishing flow rather
than assuming the portal button works.

## Approval, error, and replay behavior

- `draft_support_ticket` stores the exact proposed payload; it creates no ticket.
- `create_support_ticket` and `distribute_service_review` require **platform MCP
  approval**, in addition to the conversational confirmation in the instructions.
- Non-interactive invocation raises `ApprovalRequiredError` instead of
  auto-approving a write. The CLI chat displays the tool and arguments and
  preserves a denial.
- Retrying a ticket creation returns the same ticket; retrying distribution of
  the same pack/channel returns the same mock receipt.
- A changed report gets a new immutable ID. Downloads return the saved
  Markdown, not another model-generated approximation.
- Unknown countries, months, personas, services and IDs are explicit errors.
  No silent country fallback, fabricated answer or success-shaped error.

## Tracing and evaluation

```powershell
python -m agents.shared.trace --scenario 06_l1_support --mode azure-monitor
python -m agents.shared.trace --scenario 07_service_review --mode azure-monitor
python -m agents.shared.evaluate --scenario 06_l1_support
python -m agents.shared.evaluate --scenario 07_service_review
```

These scenarios use their own queries and fixture-derived evidence, not the
Contoso Travel evaluation set. The shared load-test script also selects these
scenario-specific prompts unless an explicit `--prompts` file is supplied.
The default queries never require approved
ticket creation or distribution. Exact arithmetic, source links, approval
handling, idempotency and no-send semantics are covered by local tests;
remote quality scores do not replace those checks.

The new agents are eligible for the existing native-agent red-team runner.
Run adversarial evaluations in a separate rehearsal session and never
auto-approve their mock-write requests.

## Work IQ identity mode (preview)

Opt-in for the L1 agent. With `CONTOSO_WORKIQ_CONNECTION` and
`CONTOSO_DEMO_ACCOUNTS` set, `create_and_invoke` attaches the
[Work IQ tool](https://learn.microsoft.com/azure/foundry/agents/how-to/tools/work-iq)
(`work_iq_preview`). In the first turn, the agent asks Work IQ, on behalf of
the signed-in user, for their Microsoft 365 profile only. It matches the
returned email to a synthetic persona and says it recognised the user through
Work IQ. Without these settings the agent keeps the presenter-selected persona.

What is real: the Teams user, their Entra profile (use demo accounts, not real
employees) and the Work IQ call. What stays synthetic: devices, runbooks,
incidents and tickets.

One-time tenant setup (a Global Administrator; done once per tenant):

1. Create the Work IQ service principal (app ID `fdcc1f02-fc51-4226-8753-f668596af7f7`).
2. Register a single-tenant app with the delegated `WorkIQAgent.Ask` permission
   (plus `offline_access`, `openid`, `profile`), and grant admin consent.
3. Create a client secret and a `RemoteA2A`/`OAuth2` project connection to
   `https://workiq.svc.cloud.microsoft/a2a/` (see the linked doc for the body).
4. Add the connection's `redirectUrl` (ARM property name; the doc calls it
   `oauthRedirectUrl`) as a Web redirect URI on the app.
5. Give the agent's runtime identity and each demo user **Foundry User** on the project.
6. Enable **Copilot Credits** pay-as-you-go billing in the Microsoft 365 admin
   center. Without it (or per-user Microsoft 365 Copilot licenses), Work IQ
   returns `403`.

Behaviour to rehearse:

- The first message from each user triggers a one-time Microsoft 365 sign-in
  (consent) request. In Teams it appears as a sign-in card; in the terminal
  chat the link is printed. Trace and eval runs stop with `ConsentRequiredError`
  instead of hanging.
- The Work IQ call adds latency to the first turn. Teams expects a first reply
  within about 15 seconds, so rehearse with both demo users before presenting.
- If Work IQ fails or returns an unmapped account, the agent says so and falls
  back to the presenter-selected persona.
- Microsoft documents a hosted agent (Teams activity sample) as the maintained
  path for per-user Work IQ in Teams. This prompt-agent path must be verified
  end to end in Teams before relying on it.

Known SDK mismatch: `azure-ai-projects` 2.1.0 nests the connection ID under
`work_iq_preview`, but the service requires a flat `project_connection_id`, so
the code passes the tool as a plain dictionary.
