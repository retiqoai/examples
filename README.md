<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# RetiQo Examples

**Models think. State remembers.**

RetiQo is trusted shared state for multi-agent systems: typed objects that agents read and write, where the host enforces who owns each record and pushes every change to the agents that subscribe. These examples show one use of it: institutional memory for teams of agents, and the learning loop it makes possible.

In each example, a proposing agent works through a series of real decisions (quarterly reorders, shipment exceptions, vendor selections, model releases, payment runs, option hedges) while reviewing agents enforce their departments' rules. Every objection becomes a **lesson** in RetiQo: the check to run next time and the facts it needs. Every later decision starts from all the lessons that apply. Knowledge compounds: a problem costs a review cycle once, then stops recurring. Partway through, the proposing agent is replaced by a new one; it catches up from the shared record, and the improvement does not reset.

Each example then replays the same decisions **without** the shared record, as a control.

The record can be trusted because no agent can rewrite another's: the contract says which role may write what, each decision, review, objection and lesson is owned by the agent that wrote it, and every operational record traces back to the decision that authorized it.

What is approved is then carried out by another agent, and only with a **lease**: a permission that the host issues when every reviewer has signed. At the end of each run the proposing agent tries to get around that, and the example prints what held and what did not.

## Results

From the offline runs. The scenarios are illustrative: the cases and rules are scripted to reflect common practice in each domain, so these figures show the mechanism at work, not a measured benchmark from a deployment. They depend only on the scenarios. A run against a RetiQo host checks that it gives the same numbers.

| Example | Decisions | Objections with memory | without | First-time approvals with memory | without | Days in review with memory | without |
|---|---|---|---|---|---|---|---|
| [Inventory reorders](examples/enterprise-multi-agent/) | 8 | 5 | 15 | 3 | 0 | 39 | 51 |
| [Shipment exceptions](examples/supply-chain-coordination/) | 8 | 6 | 22 | 4 | 0 | 12 | 17 |
| [AI service sourcing](examples/ai-agent-marketplace/) | 8 | 5 | 18 | 4 | 1 | 24 | 42 |
| [Model releases](examples/federated-learning/) | 8 | 4 | 18 | 4 | 0 | 60 | 80 |
| [Supplier payments](examples/treasury-approvals/) | 10 | 6 | 13 | 4 | 0 | 16 | 20 |
| [Options hedging](examples/options-hedging/) | 10 | 6 | 24 | 5 | 0 | 16 | 22 |

## Examples

| Example | The recurring decision | Knowledge that accumulates |
|---|---|---|
| [enterprise-multi-agent](examples/enterprise-multi-agent/) | Quarterly inventory reorders | Inbound stock, supplier quality holds, minimum order quantities, the year-end freeze, quote thresholds |
| [supply-chain-coordination](examples/supply-chain-coordination/) | Recovering delayed shipments | Cold-chain carriers, lithium shipping rules, lane documents, key-account notice, expedite justification |
| [ai-agent-marketplace](examples/ai-agent-marketplace/) | Sourcing AI analysis jobs | Data residency, disqualified providers, delivered-vs-claimed quality, price ceilings, contract terms |
| [federated-learning](examples/federated-learning/) | Releasing a model trained across hospitals | Scanner calibration, subgroup fairness, the privacy budget, shadow-mode releases |
| [treasury-approvals](examples/treasury-approvals/) | Weekly supplier payment runs | Verified bank changes, duplicate invoices, discount terms, dual approval, new-vendor W-9s |
| [options-hedging](examples/options-hedging/) | Weekly option hedges on a trading desk | Delta sizing, event-volatility structures, illiquid expiries, restricted names and their proxies, proxy betas |
| [performance-test](examples/performance-test/) | (benchmark) | How fast records reach other agents, and whether all of them do |
| [payment-run](examples/payment-run/) | A month-end supplier payment run | Nothing: it tests a host. Leases, ownership, a crash and an attack, with a list of passed checks at the end |
| [two-suppliers](examples/two-suppliers/) | One order that needs three companies | Nothing: it shows work between companies. A buyer and two suppliers, each with its own account, program and agent |
| [release-review](examples/release-review/) | Whether a hospital can trust a new version of a medical model | Nothing: it shows where a language model is worth it. The rules are in the contract; an invited company's model reads each validation report and judges it |

## The shared state model

Every example except payment-run, two-suppliers and release-review uses the same record types, defined once in [`examples/common/ledger.py`](examples/common/ledger.py) and declared in each `schema.scd`:

| Record | Who may write it | Holds |
|---|---|---|
| **Decision** | `proposer` | subject, proposal, structured terms, rationale, status, version, and the lessons applied up front |
| **Review** | the reviewers | role, verdict (`APPROVE`, `CONCERN` or `REJECT`), note, and the version reviewed |
| **Objection** | the reviewers | the check that failed, the reason, whether it blocks, and how it was resolved |
| **Outcome** | `proposer` | expected vs observed, variance, and what was learned |
| **Lesson** | `proposer` | the check, the facts it needs (as JSON), a one-line summary, and the decision that taught it |

Each `schema.scd` has the roles `proposer`, one for each reviewer, such as `finance` or `legal`, `executor` for the agent that acts, and `auditor`, which reads everything and may change nothing. The host enforces what each may do. An agent says which of its roles it takes when it joins an execution.

Agents can also message each other about a decision (`AgentMessage` interactions); the [options-hedging](examples/options-hedging/) example prints that conversation as a transcript.

Each record is a RetiQo object owned by the agent that wrote it: only the proposer changes its decision, only a reviewer changes its review. Other agents see every record through subscriptions, and an agent that joins later asks the owners for current values, so it starts from the full record.

A decision is approved only when every required role has reviewed its **current** version and no blocking objection is open. Revising a decision creates a new version, so earlier sign-offs don't carry over.

Domain records (purchase orders, shipments, payments...) carry the `decisionId` that authorized them, so operational state always traces back to who decided and why.

Records need somebody who looks after them: an agent that joins gets the values of a record only while somebody owns it, and the host deletes what an agent owned alone when that agent disappears. So the agent that replaces another one takes over its records. Their author stays the same, and the host keeps note of it.

## From approval to action

[`examples/common/clearing.py`](examples/common/clearing.py) is what makes an approval count:

1. For each version of a decision the proposer lays out a **SignOff** sheet, with one field for each reviewer. Its name contains a hash of the exact terms.
2. A reviewer that approves takes its own field and signs. By the contract only its role may write that field, and the host gives it to one agent only.
3. The proposer asks the host for a lease for that sheet. The rule in `schema.scd` holds only if every reviewer has signed, they and the proposer are different agents, and it was not carried out yet.
4. An executing agent (a bank, an ERP system, a broker) gets the order with the lease. It checks the lease with the host's public keys, as somebody without a RetiQo account would, compares the terms with the hash, asks the host who owns each signature, and only then acts.

"Different agents" matters. An agent can have several roles, and here every agent has all of them, so that the same few can play in every example. Such an agent could join once in the role of each reviewer and sign everything itself. Each example tries that, and the host issues no lease. In a system of your own, give an agent only the roles it needs.

The last question matters too: the contract says which roles have to sign, but only the executing agent knows which agents those are meant to be.

## How the learning loop works

[`examples/common/loop.py`](examples/common/loop.py) runs every example:

1. **Propose.** Start from a naive plan, then apply every lesson on record that covers this case (in a fixed rule order, so fixes compose predictably).
2. **Review.** Each reviewer checks the current version against the rules it owns. It approves, or rejects and raises a blocking objection naming the failed check.
3. **Learn.** For each objection the proposer fixes the plan and records a Lesson: the check plus the facts that made it fail (a supplier's minimum order, a verified account, a lane's documents). The same lesson is never recorded twice.
4. **Revise** and go back to review, until approved.
5. **Act**: get a lease and have the decision carried out.
6. **Record** the outcome, and move on to the next case.

A scenario is just data: the cases, the rules (how to detect a violation, what to learn, when a lesson applies, how to fix the plan), and the reviewers. Adding a new scenario doesn't need new infrastructure.

## Getting started

Requires Python 3.8 or later and [Pipenv](https://pipenv.pypa.io/) (`pip install --user pipenv`). Dependencies are declared in the `Pipfile`.

```bash
git clone https://github.com/retiqoai/examples.git retiqo-examples
cd retiqo-examples
pipenv install --dev    # creates the virtualenv, installs the SDK and pytest
pipenv shell            # activates it; later commands in this repo assume you're inside

# Run an example offline (all but payment-run and two-suppliers)
python examples/enterprise-multi-agent/main.py --offline

# Run the tests (offline, no host needed)
pytest
```

Without `pipenv shell`, prefix commands with `pipenv run` (for example `pipenv run test`). Pipenv also loads `.env` automatically.

### The RetiQo Python SDK

The examples are built on the [RetiQo Python SDK](https://github.com/retiqoai/retiqo_sdk) (package `retiqo`), a separate library. It is published on [PyPI](https://pypi.org/project/retiqo/), and `pipenv install` installs it for you. The examples need version 0.6.0 or later: with it, an agent says which of its roles it takes. The SDK is needed even for offline runs, because the agents use its actor interface.

To add the SDK to your own project:

```bash
pipenv install retiqo    # or: pip install retiqo
```

Check the installed version with `pipenv graph` or `pip show retiqo`. The SDK's [README](https://github.com/retiqoai/retiqo_sdk#readme) and [Quick Start](https://github.com/retiqoai/retiqo_sdk/blob/main/QUICK_START.md) cover its API. To try unreleased changes, install from source with `pipenv install git+https://github.com/retiqoai/retiqo_sdk.git#egg=retiqo`.

### Running against a RetiQo host

> **The host only accepts agents that were provisioned in advance.** Every agent must first be created in the portal, in your application, and the application must be deployed to the instance host you connect to. The examples never create agents on the fly: they use the enrollment tokens you list in `.retiqo/devices.txt`, and stop with an explanation if there aren't enough.

Offline runs need nothing else. To run the same examples on RetiQo infrastructure you need access to a RetiQo instance host and its portal: the portal's web address, and the host's WebSocket URL (for example `wss://host.example.com/ws`). Then, in the portal:

1. **Create an application.** *Applications → Create Application.* Give it a name (for example "RetiQo examples") and copy its ID.
2. **Deploy it to your instance host.** Open the application and add an *App Deployment* for the instance your host URL points to. Agents can't open a channel for an application that isn't deployed to that instance.
3. **Create the agents.** *Agents → Register agent*, once per agent, in the application from step 1. Any name will do. Leave out the roles: step 5 adds them.

   Create **8**. The largest example uses 8 agents at once, and agents are reused across examples and runs. Copy each agent's enrollment token: open the agent and choose *Create enrollment token*. It is shown once and works once, within 7 days.
4. **Create a contract for each example you want to run.** Open the application and add a contract, pasting that example's `schema.scd` as its State Channel Definition, and copy its ID. When a new version of this repository changes a `schema.scd`, paste it into the same contract again: the examples check that the portal has the same one.
5. **Give the agents their roles.** On the page of each contract, choose *Give roles to agents*, then *All roles* and *All agents*. An agent can have many roles; in each execution it takes one of them. New roles count from the next time an agent joins.

Then, in the repository:

```bash
cp .env.example .env            # set RETIQO_HOST_URL, RETIQO_APP_ID and the contract ID of each example you run
mkdir -p .retiqo
# one enrollment token per line, from step 3
printf '%s\n' <token-1> <token-2> ... <token-8> > .retiqo/devices.txt

python examples/options-hedging/main.py      # no --offline
```

An example takes one to four minutes, ends with a list of checks (`PASS`, `FAIL`, or `SKIP` if something could not be checked) and exits with 0 if none failed. `DEBUG=1` shows where a run broke off. To watch one, open the **Overview** page of the portal while it runs. If its connection breaks, it waits up to three minutes for the host to give up on the lost agents and then removes its execution; whatever is left over can be ended on the same page, and the host removes it after 30 minutes without agents. The checks of the leases' signatures need a recent `cryptography` package: `pipenv install` brings it, otherwise use `pip install "retiqo[verify]"`.

You can run several at once, with the same 8 agents: an agent can take part in several executions at the same time, and what it does in one can't be seen in another.

```bash
for e in treasury-approvals options-hedging payment-run; do
  python examples/$e/main.py > $e.log 2>&1 && echo "$e passed" || echo "$e FAILED, see $e.log" &
done; wait
```

Each run takes longer that way. Run the performance test alone if you want to use its figures.

### Three companies

In the examples above, one company runs every agent. In [two-suppliers](examples/two-suppliers/) there are three: a buyer hosts the execution and invites two suppliers, who join with accounts, agents and programs of their own. Its settings are kept apart from the ones here, and [its README](examples/two-suppliers/README.md#set-it-up) takes each company through the portal. The soak test leaves it out.

### A language model that decides

The agents in the examples above follow rules, and rules need no model. In [release-review](examples/release-review/) the decision can't be written as a rule: is this validation report sound, or does it play down a problem? An invited company decides that with a model on its own hardware, and [its README](examples/release-review/README.md) shows how to set it up. The contract still enforces what can be a rule, whatever the model says. It has three versions, and `python examples/release-review/versions.py` shows what each one changed. The soak test leaves this example out as well.

### Soak test: an hour of work

[`tools/soak.py`](tools/soak.py) shows whether a host stays correct, and as fast, over time. It repeats the examples for an hour, two at a time, and keeps one more execution open all along, in which records change five times a second and the readers are compared with the writer every minute.

```bash
python tools/soak.py --minutes 10   # a short one first
python tools/soak.py                # one hour
```

It uses the same 8 agents and contracts, leaves out examples that have no contract ID in `.env`, and ends by itself with every execution closed. Ctrl-C ends it early in the same way. The summary and the log of each run are in `soak/<date>/`, and it exits with 0 if nothing failed. Don't update or restart the host meanwhile: a lost connection counts as a failure.

The first time each agent is used, it is provisioned: it generates its own key pair and registers its address with the host, which moves it from Pending to Active. Its address and private key are saved to `.retiqo/credentials.json`, readable only by you, and reused on every later run. **Keep `.retiqo/` private.** It is git-ignored; never commit or share it. If you lose it, create a new enrollment token for each agent in the portal and replace the lines in `devices.txt`.

## Repository layout

```
examples/
  common/                  shared code: shared state model, actor, runtime, offline simulation
  <example>/main.py        the flow
  <example>/schema.scd     State Channel Definition
  <example>/README.md      what the example shows
tests/                     offline tests for the shared state model, schemas and every example
tools/soak.py               repeats the examples against a host for an hour
tools/sync_memory_schema.py  keeps the memory classes, and who may write them, identical in every schema.scd
```

## Offline mode

`--offline` replaces the RetiQo host with an in-process simulation (`examples/common/local.py`) that implements the parts of the API the examples use: publish/subscribe, object ownership, attribute updates, interactions, roles and leases. It is a teaching and testing aid. It has no persistence, signing, consensus or network, and its performance figures say nothing about a real host.

## Links

- [RetiQo Python SDK](https://github.com/retiqoai/retiqo_sdk)

## License

Apache 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). All companies, tickers, people, invoices and figures in the examples are fictional, and nothing in them is financial or trading advice.
