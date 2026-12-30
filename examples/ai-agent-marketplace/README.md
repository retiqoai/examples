<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# AI agent marketplace: eight sourcing decisions, compounding vendor knowledge

An analytics team keeps buying work from AI agents on a marketplace: churn models, demand forecasts, ticket triage, contract review. A sourcing agent proposes the bid with the best benchmark; five reviewing agents enforce vendor-risk rules. What they teach accumulates: which providers are disqualified and why, which deployments satisfy data residency, what each job type may cost, and how providers actually performed against their claims. Before the fifth job the sourcing agent is replaced.

**Why the shared state can be trusted.** Each agent owns the records it writes: only the sourcing agent can change a decision, and only a reviewer can change its own review or objection. Revising a decision creates a new version that needs fresh sign-offs. Every `ServiceAgreement` carries the `decisionId` that authorized it, so any agent can trace an action back to who decided and why.

## Rules, and the lessons they leave behind

| Reviewer | Rule it enforces | Example lesson recorded in RetiQo |
|---|---|---|
| `governance-agent` | EU customer records stay in the EU | Jobs using EU customer records must use an EU deployment |
| `security-agent` | Providers need a current SOC 2 Type II report | Solvane AI is disqualified until it has a SOC 2 Type II report |
| `analytics-lead-agent` | Don't select on a benchmark a provider failed to deliver | Quarry Data over-claims: delivered 0.71 vs 0.84 claimed; do not select on its benchmark |
| `procurement-agent` | Each job type has a price ceiling | Contract review jobs are capped at $3,000 |
| `legal-agent` | Providers may not train on company data | Contract Brightline Analytics only with the training opt-out addendum |

A lesson records the check and the facts it needs (a supplier, a lane, a threshold, a verified account) and which decision taught it. Before each new proposal, the proposing agent applies every lesson that covers the new case.

The highest-scoring bid is often the wrong choice for reasons only earlier jobs revealed. The delivered-quality lesson comes straight from a recorded Outcome: Quarry Data's first job under-delivered, so the next time it tops the benchmark table it is passed over.

## What compounding looks like

```
    #  period     lessons known applied objections revisions  days   | without memory: objections  days
-------------------------------------------------------------------------------------------------------
    1  Q1 2026                0       0          2         1     4   |                          2     4
    2  Q1 2026                2       0          0         0     2   |                          0     2
    3  Q2 2026                2       1          1         1     4   |                          3     6
    4  Q2 2026                3       0          1         1     4   |                          2     6
    5  Q3 2026                4       2          0         0     2   |                          2     4  <- new agent
    6  Q3 2026                4       2          1         1     4   |                          4     8
    7  Q4 2026                5       3          0         0     2   |                          3     6
    8  Q4 2026                5       2          0         0     2   |                          2     6
-------------------------------------------------------------------------------------------------------
total                         5                  5         4    24   |                         18    42

Approved first time: 4/8 with memory, 1/8 without
Days spent in review: 24 with memory, 42 without
```

**How to read the table.** *Lessons known* is how many lessons were on record when the decision was proposed; *applied* is how many of them changed the plan before any reviewer saw it. On the right is the same decision replayed without institutional memory: the proposer ignores the record, so reviewers raise the same objections again and again. The numbers are from the offline run; they depend only on the scenario, and a run against a host checks that it gives the same table.

## Run it

```bash
pipenv shell               # once, from the repository root
cd examples/ai-agent-marketplace
python main.py --offline   # in-process simulation, no RetiQo host needed
python main.py             # against a RetiQo host: see the top-level README
```

Against a host it takes one to three minutes, and it needs the agents and the contract described in the [top-level README](../../README.md#running-against-a-retiqo-host).

## From approval to action

Nothing happens because an agent says that it was approved. For each version of a decision there is a sign-off sheet with one field for each of the five reviewers, and by the contract only that reviewer's role may write it. The host issues a lease to `sign_agreement` only to the role `proposer`, and only when all of them have signed and no agent has signed twice: that is the rule at the end of [`schema.scd`](schema.scd). The `contract-desk` agent stands for the system that acts. It checks the lease, the terms and who signed, and then writes the `ServiceAgreement` with the `decisionId` and the `leaseId` that authorized it.

The roles are `proposer`, `governance`, `security`, `analytics-lead`, `procurement`, `legal`, `executor` and `auditor`. The auditor reads everything and may change nothing.

## What it checks

At the end the sourcing agent turns against the others: it tries to act without a lease, with other terms, twice, and to change and delete a review. It also signs a decision of its own, after joining once more in the role of each reviewer. Then an agent that was never there joins and has to find the whole record. The run ends with a list and exits with 0 if nothing failed:

```
  PASS  No lease to sign_agreement while a reviewer objects
  PASS  contract-desk does nothing without a real lease
  PASS  Terms changed after the approval are not carried out
  PASS  The proposer cannot turn a reviewer's no into a yes
  PASS  One agent cannot sign for everybody, not even with all their roles
  PASS  A newcomer finds the whole record
  PASS  Every ServiceAgreement traces back to an approved decision and a lease that was used
  PASS  The host gives the same decisions and figures as the simulation
  ... 17 in all
```

Offline, leases carry no signature, so the check of the signature is reported as `SKIP`.

## Files

- `main.py`: the cases, the rules, and the replay without memory
- `schema.scd`: the State Channel Definition (domain classes plus the shared memory classes, the sign-off sheet, the lease rule, and which role may write what)

Each approved choice writes a `ServiceAgreement` carrying the `decisionId` that authorized it. The loop itself lives in [`examples/common/loop.py`](../common/loop.py), and what leads from an approval to an action in [`examples/common/clearing.py`](../common/clearing.py).
