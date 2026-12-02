# Belgium — Maaltijdcheque

**Market code:** BE
**Scheme family:** Employer-funded meal cheque, electronic only
**Contoso Benefits status:** Small market, low float dependence

## How the scheme works

Employers issue meal cheques with a fixed employer and employee split. The
employer share is exempt from social contributions provided the statutory
conditions are met. Issuance is electronic; paper cheques are no longer
permitted.

## Binding obligations

- Cheques must be issued **electronically**. The paper mandate is fully in force.
- One cheque per working day, tied to actual days worked.
- Cheques carry a **fixed validity window** and expire if unused.
- Restricted to food retail and prepared meals.
- Merchant commissions are capped.

## Why expiry rules matter

An expiry rule shortens the life of unspent balance. It reduces the average
holding period, which reduces float. The effect is bounded and predictable
rather than structural: prefunding still happens, the money simply sits for a
shorter time.

Belgium's low float dependence means expiry changes here are a margin question,
not a business-model question.

Note that a binding social-partner opinion carries the force of a mandate in
this market even before it appears in statute.

## Operational surface

- Expiry handling must be implemented in the ledger and surfaced to workers.
- Unused-value treatment at expiry follows defined rules and must be auditable.
- Worker communication before expiry reduces complaints and unspent value.
