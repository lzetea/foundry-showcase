# Brazil — Programa de Alimentacao do Trabalhador (PAT)

**Market code:** BR
**Scheme family:** Employer-funded meal benefit, ring-fenced to food retail
**Contoso Benefits status:** Largest single market by benefit volume

## How the scheme works

Employers enrol in PAT and prefund a dedicated meal-benefit account for each
enrolled worker. Contoso Benefits issues the credit to the worker's card or
wallet and settles with accredited merchants on redemption.

The defining mechanic is **prefunding**. Employer money arrives before the
worker spends it, and the unspent balance sits with the operator until
redemption. That balance is the float, and in Brazil it is the single largest
contributor to Contoso Benefits' local revenue.

## Binding obligations

- Credits are **ring-fenced to food retail**. They may not be withdrawn as cash
  and may not be spent outside accredited food-service categories.
- The employer contribution attracts tax relief up to a statutory ceiling.
  Contoso Benefits must report enrolled headcount and benefit value.
- Merchant commissions are capped. Contoso Benefits may not exceed the cap on
  accredited food-service merchants.
- Workers must be able to check balance and transaction history.

## Why settlement mechanics matter

Any proposal that lets meal-benefit credits settle over the **national
instant-payment rail** rather than through a prefunded, ring-fenced account
attacks the float directly. Under an instant-payment model the employer's money
moves at the moment of spend, so there is no held balance.

The volume may survive such a change. The float generally does not. Treat any
instant-payment settlement proposal in Brazil as a float-structure question,
not a payments-plumbing question.

## Operational surface if settlement changes

- Funding and ledger flows must support just-in-time settlement.
- Merchant accreditation and category enforcement must continue to work when
  the money no longer flows through a ring-fenced account.
- Employer contracts reference prefunding explicitly and would need re-papering.
- Worker-facing balance semantics change: there is no stored balance to show.

## Related material

See the 2023 PAT reform precedent memo for what a comparable change cost last
time, and the instant-payment legal opinion for the standing of settlement-rail
proposals.
