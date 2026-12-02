# Scenario 07 - The time-stealer

Part of the [Contoso Benefits use case](../README.md); a five-minute demo:
scattered synthetic operational counters become a service-review pack and a
simulated delivery receipt. Native Foundry agent: `contoso-demo-service-review`.

Follow [shared setup and publishing](../tools/README.md) first.
All Contoso Benefits operational records, SLA rules, template content and recipients
are fictional.

```powershell
python -m agents.benefits.07_service_review.create_and_invoke --chat   # create a version + rehearse in the terminal
```

## Presenter flow

Start a fresh Teams chat with the new agent.

| Step | Prompt or action | Expected evidence |
| --- | --- | --- |
| 1 | `Give me September 2026's service KPIs for Spain.` | Synthetic September counters, computed values/units, explicit SLA pass/breach results and August comparison. |
| 2 | `Build the monthly service review pack with our template.` | A saved review pack with exact KPI/SLA facts, executive summary, trends, actions, caveats and sources. Follow the download link. |
| 3 | `Send it to the service delivery managers in Teams.` | The synthetic recipient list and a confirmation request. |
| 4 | Confirm, then approve the MCP action. | A persistent **simulated** receipt stating that no Teams posts or Outlook emails were sent. |

Use Brazil or France to show a different dataset and SLA outcome. Available
periods are August and September 2026. A missing country is clarified; an
unavailable period produces an explicit error rather than another month's data.

The Teams conversation is real. Distribution to the other managers is mocked;
do not present a mock receipt as proof that an email/post was sent.

## Deterministic rather than invented

The [domain module](domain.py) computes KPIs from raw fixture counters and
compares unrounded values against the [synthetic rules](../../../data/contoso-benefits/service_review.json).
The same computed facts feed the tool response and generated report. The model
explains them; it does not calculate the SLA status or invent the report.

The saved pack has a stable ID. Rebuilding identical facts returns that pack;
repeating distribution to the same channel returns the same receipt. A
changed pack produces a new ID.

**No ROI estimate:** today's reporting hours and time saved remain unknown.
A credible savings figure needs a baseline supplied by the process owner.
Demonstrating a fast tool call does not establish monthly savings.

## IQ mapping

- **Fabric IQ role:** mocked raw operational data and deterministic KPI tools.
- **Foundry IQ:** real retrieval, when enabled, over synthetic template/SLA
  documents; explicit local mock fallback otherwise.
- **Work IQ role:** mocked directory and distribution; no Microsoft Graph
  permissions or real messages are needed.

See [instructions](instructions.md), [create/invoke](create_and_invoke.py),
[scenario adapter](scenario.py), [domain tests](../../../tests/test_benefits_service_review.py)
and [MCP journey tests](../../../tests/test_benefits_tools.py).
