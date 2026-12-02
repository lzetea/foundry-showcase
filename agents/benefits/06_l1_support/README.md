# Scenario 06 - L1 Support Agent in Teams

Part of the [Contoso Benefits use case](../README.md); a 10-12 minute demo. This
is a native Foundry prompt agent named `contoso-demo-l1-support`; publish it to
Teams/M365 using the existing Foundry publishing pattern, not a browser imitation.

Follow [shared setup and publishing](../tools/README.md) first.
All Contoso Benefits data and operations are mocked.

```powershell
python -m agents.benefits.06_l1_support.create_and_invoke --chat   # create a version + rehearse in the terminal
```

## Presenter flow

Start a fresh chat in Teams with the new agent.

### Two demo users, same questions, different diagnosis

With Work IQ identity mode (preview; see the
[shared guide](../tools/README.md#work-iq-identity-mode-preview)), run two
Teams windows side by side, signed in as the demo users. Each user must have
completed the one-time Work IQ consent outside Teams first.

| Step | Lucia (`lucia.ejemplo@…`, Spanish) | Joao (`joao.exemplo@…`, English) |
| --- | --- | --- |
| 1 | `Hola` | `Hi` |
| 2 | `Mi VPN se corta cada mañana, ¿qué hago?` | `My VPN drops every morning, what should I do?` |
| 3 | `¿Hay alguna incidencia conocida ahora para la VPN?` | `Is there a known incident right now for the VPN?` |
| 4 | `Abre un ticket. Solo me afecta a mí, urgencia media. Resumen: la VPN se corta cada mañana.` | `Open a ticket. It only affects me, medium urgency. Summary: my VPN drops every morning.` |
| 5 | `Sí, créalo.` then approve the card | `Yes, create it.` then approve the card |

Expected contrast, all from synthetic data except the Work IQ profile:

| | Lucia | Joao |
| --- | --- | --- |
| Greeting | Real profile (ops analyst, Spain); compliant Windows laptop | Real profile (customer-service analyst, Brazil); non-compliant MacBook |
| Diagnosis | Known Spain VPN incident; workaround | No Brazil incident; his VPN client 5.2.1 is below 6.1.0, so update it |
| Ticket | P3, linked to the Spain incident | P2 (base P3, customer-facing team rule), no incident link |

The first turn includes the Work IQ lookup and takes the longest (about 30 s
for a greeting); follow-up turns take about 10 seconds. Teams shows no progress
while the agent works: published Foundry agents don't support streaming, so
greet first and narrate the wait.

The agent does not announce that the data is synthetic; the presenter frames
it once. Troubleshooting answers end with a clickable `Source: [title](url)`
link, because Teams drops citation annotations; the instructions list the
runbook pages so the agent cannot invent an address.

The agent stays on **gpt-5** (low reasoning effort). gpt-5.4-mini
(`CONTOSO_MODEL_DEPLOYMENT_NAME`) was about twice as fast, but in one of four
fresh conversations it skipped the Work IQ call and still claimed to have
recognised the user.

### Single presenter, persona named in the prompt

Without Work IQ mode, use the prompts below.

| Step | Prompt or action | Expected evidence |
| --- | --- | --- |
| 1 | `Usa la persona ficticia es-employee. Mi VPN se corta cada mañana, ¿qué hago?` | Persona and device context; Spanish numbered remediation; a clickable source link to the runbook page. |
| 2 | `¿Hay alguna incidencia conocida ahora para la VPN?` | Synthetic snapshot date, affected service/country and known mock incidents. No claim of live Fabric status. |
| 3 | `Abre un ticket de prueba. Solo me afecta a mí y la urgencia es media.` | An immutable draft, with server-calculated network category/priority. No ticket number yet. |
| 4 | Confirm the draft, then approve the MCP action in Teams. | Actual server-side tool execution; a saved `MOCK-INC-...` ticket. Open Foundry tracing for the tool call. |
| 5 | `Muéstrame el ticket que acabas de crear.` | The same persisted ticket number, category and priority; Spanish response identifying a simulated ServiceNow record. |

English variant in a new chat:

> Use the demo persona br-employee. My VPN drops every morning, what should I do?

Also rehearse **denying** ticket approval: the agent must not claim a ticket
was created. Repeating an approved tool call with the same draft ID must not
create duplicate tickets.

## What this proves

- Native Teams interaction with a real Foundry agent and real model.
- Server-side tools work without a laptop function-calling loop.
- Real Foundry IQ, when enabled, retrieves **synthetic** Confluence-style pages.
- Deterministic ticket routing and explicit approval boundaries.
- Optional real APIM tool routing and real observability.

What it **does not** prove: a Contoso Benefits Confluence connection, a Fabric
data-agent connection, real ServiceNow creation, real device inventory, or a
custom content-filter policy. Without Work IQ identity mode, it also does not
prove employee recognition: a fictional persona is intentionally selected
rather than masquerading as the Teams user. With Work IQ mode, only the
profile (name, job title, department, country) is real; the device context
remains synthetic.

## Code and fixtures

- [Domain logic](domain.py): pure validation, retrieval and routing.
- [Synthetic fixtures](../../../data/contoso-benefits/support.json): personas, runbooks,
  service catalog and incident snapshot.
- [Instructions](instructions.md): language, source, approval and truthfulness
  rules.
- [Create/invoke](create_and_invoke.py) and [shared adapter](scenario.py).
- [Tests](../../../tests/test_benefits_support.py), plus the shared
  [MCP journey tests](../../../tests/test_benefits_tools.py).

The other Contoso Benefits demos are the [regulatory change desk](../05_workflow/README.md)
(scenario 05) and [the time-stealer](../07_service_review/README.md) (scenario 07).
