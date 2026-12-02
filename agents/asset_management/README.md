# Use case 3 — Woodgrove Asset Management: an RFP & DDQ copilot

Woodgrove Asset Management is a fictional multi-affiliate asset manager. Its RFP team answers
consultants' due-diligence questionnaires (DDQs) from approved content, fund data and compliance
rules. One scenario covers this use case:

| # | Scenario | What it shows |
|---|----------|---------------|
| 08 | [RFP & DDQ Copilot](08_rfp_copilot/README.md) | One Foundry agent published to **Teams** orchestrates Foundry IQ over **SharePoint**, an existing REST API exposed as an **MCP** server by API Management, a **LangChain** agent and a compliance agent over **A2A**, with approval-gated writes and versioned agent evaluations. |

Unlike the other use cases, it runs in its own Foundry project with its own standalone
[infrastructure](../../infra/scenarios/rfp-copilot.bicep) on top of the sandbox, and needs a
Microsoft 365 tenant for SharePoint and Teams. Start with the
[scenario README](08_rfp_copilot/README.md); the [presenter runbook](08_rfp_copilot/RUNBOOK.md)
has a tested live-demo flow.

![Woodgrove RFP & DDQ Copilot architecture](../../docs/images/architecture-rfp-copilot.png)
