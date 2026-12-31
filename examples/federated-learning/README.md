<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# Federated learning: eight release decisions across hospitals

Three hospitals train a chest X-ray model together without sharing patient data. After each training round a coordinator agent proposes releasing the aggregated model; clinical validation, privacy and clinical governance agents enforce the release rules. Only metrics and decisions are written to RetiQo. Before round 15 the coordinator is replaced by a new agent, which inherits the release playbook.

**Why the shared state can be trusted.** Each agent owns the records it writes: only the coordinator can change a decision, and only a reviewer can change its own review or objection. Revising a decision creates a new version that needs fresh sign-offs. Every `ModelRelease` carries the `decisionId` that authorized it, so any agent can trace an action back to who decided and why.

## Rules, and the lessons they leave behind

| Reviewer | Rule it enforces | Example lesson recorded in RetiQo |
|---|---|---|
| `clinical-validation-agent` | Sites whose scanner shifts the model need a calibration layer | Any site imaging with the Vireo X9 needs its local calibration layer in the release |
| `clinical-validation-agent` | Keep the AUC gap between age groups under 0.05 | Reweight by age group before release; keep the subgroup AUC gap under 0.05 |
| `privacy-officer-agent` | Stay within the lifetime differential-privacy budget | Near the lifetime budget of 4.0, train with the higher noise multiplier (epsilon 0.02 per round) |
| `clinical-governance-agent` | Production release needs validation at all three sites | If fewer than 3 sites validate, release in shadow mode instead |

A lesson records the check and the facts it needs (a supplier, a lane, a threshold, a verified account) and which decision taught it. Before each new proposal, the proposing agent applies every lesson that covers the new case.

Lessons generalize. The calibration learned for site B's new Vireo X9 scanner in round 12 is applied automatically in round 16, when site C installs the same scanner: no objection, no lost week.

## What compounding looks like

```
    #  period     lessons known applied objections revisions  days   | without memory: objections  days
-------------------------------------------------------------------------------------------------------
    1  Round 12               0       0          1         1    10   |                          1    10
    2  Round 13               1       1          1         1    10   |                          2    10
    3  Round 14               2       2          0         0     5   |                          2    10
    4  Round 15               2       2          1         1    10   |                          2    10  <- new agent
    5  Round 16               3       3          0         0     5   |                          2    10
    6  Round 17               3       3          1         1    10   |                          3    10
    7  Round 18               4       3          0         0     5   |                          3    10
    8  Round 19               4       4          0         0     5   |                          3    10
-------------------------------------------------------------------------------------------------------
total                         4                  4         4    60   |                         18    80

Approved first time: 4/8 with memory, 0/8 without
Days spent in review: 60 with memory, 80 without
```

**How to read the table.** *Lessons known* is how many lessons were on record when the decision was proposed; *applied* is how many of them changed the plan before any reviewer saw it. On the right is the same decision replayed without institutional memory: the proposer ignores the record, so reviewers raise the same objections again and again. The numbers are from the offline run; they depend only on the scenario, and a run against a host checks that it gives the same table.

No patient data is written to RetiQo: records hold metrics, decisions and reasons only.

## Run it

```bash
pipenv shell               # once, from the repository root
cd examples/federated-learning
python main.py --offline   # in-process simulation, no RetiQo host needed
python main.py             # against a RetiQo host: see the top-level README
```

Against a host it takes two and a half to four minutes, and it needs the agents and the contract described in the [top-level README](../../README.md#running-against-a-retiqo-host).

## With an auditor from another company

`with_auditor.py` runs the same decisions without an auditor of its own. An invited company takes that role with an agent it runs itself.

1. In the portal, open the contract and choose *Invite a company* with the role `auditor`. The other company accepts, creates an agent under *Joined* and downloads the setup file.
2. The host company starts its side. It waits for the auditor before the first decision:

   ```bash
   python with_auditor.py --execution model-releases
   ```
3. The auditor's company sets up the [ready-made agent](https://github.com/retiqoai/retiqo_sdk/blob/main/retiqo/agent/README.md) and gives the same name of the execution when it is asked for it:

   ```bash
   retiqo-agent setup ~/Downloads/<setup file> --name "Auditor"
   retiqo-agent start
   ```

The execution stays open until you press Enter, so that the auditor can look at everything.

In [release-review](../release-review/), an invited company does not only read: a language model of its own decides.

## From approval to action

Nothing happens because an agent says that it was approved. For each version of a decision there is a sign-off sheet with one field for each of the three reviewers, and by the contract only that reviewer's role may write it. The host issues a lease to `release_model` only to the role `proposer`, and only when all of them have signed and no agent has signed twice: that is the rule at the end of [`schema.scd`](schema.scd). The `model-registry` agent stands for the system that acts. It checks the lease, the terms and who signed, and then writes the `ModelRelease` with the `decisionId` and the `leaseId` that authorized it. Here the coordinator is not replaced politely: it crashes. Its standby lined up as the heir of its records beforehand, so when the host gives up on the connection, after about two minutes, the standby gets them. Without an heir the host would delete them.

The roles are `proposer`, `clinical-validation`, `privacy`, `clinical-governance`, `executor` and `auditor`. The auditor reads everything and may change nothing.

## What it checks

At the end the coordinator turns against the others: it tries to act without a lease, with other terms, twice, and to change and delete a review. It also signs a decision of its own, after joining once more in the role of each reviewer. Then an agent that was never there joins and has to find the whole record. The run ends with a list and exits with 0 if nothing failed:

```
  PASS  No lease to release_model while a reviewer objects
  PASS  model-registry does nothing without a real lease
  PASS  Terms changed after the approval are not carried out
  PASS  The proposer cannot turn a reviewer's no into a yes
  PASS  One agent cannot sign for everybody, not even with all their roles
  PASS  A newcomer finds the whole record
  PASS  Every ModelRelease traces back to an approved decision and a lease that was used
  PASS  The host gives the same decisions and figures as the simulation
  ... 17 in all
```

Offline, leases carry no signature, so the check of the signature is reported as `SKIP`.

## Files

- `main.py`: the cases, the rules, and the replay without memory
- `with_auditor.py`: the hosting side when another company is the auditor
- `schema.scd`: the State Channel Definition (domain classes plus the shared memory classes, the sign-off sheet, the lease rule, and which role may write what)

Each approved release writes a `ModelRelease` (production or shadow) carrying the `decisionId` that authorized it. The loop itself lives in [`examples/common/loop.py`](../common/loop.py), and what leads from an approval to an action in [`examples/common/clearing.py`](../common/clearing.py).
