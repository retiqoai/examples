<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# Two suppliers

A buyer orders 40 pump skids. One supplier makes the frames, another one the motors. They are three companies, and each has its own RetiQo account, its own agent and its own program. The work succeeds only if all three keep to one plan, and none of them has to trust the others' software.

| Company | Role in the contract | Program | Does |
|---|---|---|---|
| The buyer | `buyer` | `buyer.py` | hosts the execution, places the order, confirms deliveries, pays |
| The frame supplier | `frame-supplier` | `supplier.py frames` | offers, agrees to the date, produces, ships |
| The motor supplier | `motor-supplier` | `supplier.py motors` | the same for motors |

It needs a RetiQo host and version 0.6.0 or later of the SDK. There is no `--offline`: the point is what the host does between companies.

## What happens

1. The buyer opens the execution and writes the order, with the date it would like.
2. Each supplier writes an offer. Its price can be read by the buyer, but not by the other supplier.
3. The motors take longer, so the buyer moves the date. Both suppliers agree to the new one, each in a field that only it can write.
4. The buyer places the order. Now each supplier gets a lease for `start_production`. Its factory, which has no RetiQo account, checks that lease with the host's public keys and starts.
5. Each supplier ships, and the buyer confirms what arrived. Only then does the buyer get a lease for `pay_supplier`, which its bank checks in the same way.

## What it checks

Each program also tries what it must not be able to do, and prints at the end what held. It exits with 0 if nothing failed.

- A supplier can't open an execution, see the other supplier's price or confirm for somebody else. Neither can the buyer confirm for a supplier.
- No factory gets a lease before all three have committed, and the buyer gets none for goods that have not arrived, or for a delivery that is paid.
- An agent leaves an execution that runs another contract than the one its company accepted, and a factory refuses a lease that was issued under another one.
- A lease names the company that holds it.

The rules are in [`schema.scd`](schema.scd). `different_companies` matters most: the buyer hosts the execution, so it could give agents of its own the suppliers' roles and confirm in their name. The host then sees three confirmations by one company and issues no lease.

The buyer's company can read both prices, as the contract says. The names of objects can be seen by every agent in the execution, so they say nothing confidential. The bank checks what the lease covers, which is one delivery. Amounts and account numbers are left out here; [payment-run](../payment-run/) has those.

## Set it up

You need three accounts in the portal. To try it out alone, use three email addresses of your own, and sign out in between or use separate browser profiles. Joining is free, so only the buyer needs a plan. The suppliers' agents count toward the buyer's plan: the three of them take 3 agents.

**The buyer**

1. In your application, which has to be deployed to your instance, *Create Contract*, and paste [`schema.scd`](schema.scd) as its State Channel Definition.
2. *Agents*: register an agent in that application, and create its enrollment token.
3. On the contract's page, choose *Give roles to agents*, then the role `buyer` and this agent, and no other role.
4. On the same page, choose *Invite a company* twice: the frame supplier's email with the role `frame-supplier`, and the motor supplier's with `motor-supplier`. Send each its link.
5. Run this, and enter the instance's WebSocket URL (*Hosts*), the application's ID, the contract's ID and fingerprint, and the token:

   ```bash
   python examples/two-suppliers/configure.py buyer
   ```

**Each supplier**

1. Open the link, sign in or create an account with the address that was invited, read the contract and choose *Accept*.
2. *Joined → the contract*: create an agent. Its enrollment token is shown once.
3. Run this, and enter what the same page shows under *Connect*, the fingerprint and the token:

   ```bash
   python examples/two-suppliers/configure.py frames     # or motors
   ```

The settings are kept in `.env.<company>` and `.retiqo/<company>/`, readable only by you. Git ignores both. The first run gives the agent its own key, and the token is used up. If you lose that folder, create a new token and run `configure.py` again.

## Run it

Each company on its own computer, in any order:

```bash
python examples/two-suppliers/buyer.py
python examples/two-suppliers/supplier.py frames
python examples/two-suppliers/supplier.py motors
```

They wait up to 30 minutes for each other (`--wait` changes that), and the order itself takes about 15 seconds. If you have the settings of all three on one computer, this starts them together:

```bash
python examples/two-suppliers/main.py
```

## Let Claude be a supplier

The programs follow fixed rules. Instead of `supplier.py`, a supplier can take part with Claude, through the ready-made agent of the SDK (version 0.6.0 or later). Give the others more time to answer, because people and models are slower than programs:

```bash
python examples/two-suppliers/buyer.py --answer 15
python examples/two-suppliers/supplier.py motors --answer 15
```

As the frame supplier, open *Joined → the contract* in the portal, create an agent, download the setup file and follow [the agent's README](https://github.com/retiqoai/retiqo_sdk/blob/main/retiqo/agent/README.md). The name of the execution is `pump-skid-order`. Then tell Claude, for example:

> We make the frames. Offer them for 640 EUR apiece, from February 22, 2027. If the buyer moves the date later, agree to it. When the order is placed, get the lease for production, then report the delivery of all 40.

Claude finds the rest in the contract: which values to write, and when it can get the lease.

Before you let a model act, set what it may not do. For example, no offer below 600 EUR, and a person approves the lease that starts production:

```bash
retiqo-agent limit FramesOffer.unitPrice --at-least 600
retiqo-agent ask-first lease_start_production
```

A model on your own server can take Claude's place. Put the text above in `frames.md`, and see with `--dry-run` what it would do:

```bash
retiqo-agent work --model-url http://localhost:8000/v1 --model <model> --instructions frames.md --dry-run
```

## Follow it

To follow a run, open *Overview* as the buyer, or *Joined → the contract* as a supplier. A supplier's map leaves out the other supplier's offer.

## If it doesn't work

| What you see | Why |
|---|---|
| "waits for the buyer to open pump-skid-order", and nothing more | The buyer's program is not running, or it uses another host or name |
| "runs a version of the contract that your company has not accepted" | The buyer changed the contract. Accept the new version under *Joined*, and put its fingerprint in `RETIQO_CONTRACT_SHA256` in `.env.<company>` |
| `ContractMismatch` | `RETIQO_CONTRACT_SHA256` in `.env.<company>` is not the fingerprint of the contract that runs |
| "waits for the host to give up on an earlier run" | A program was killed before it could sign off. This takes about two minutes |
| "does not have the role ..." | The buyer's agent was not given the role `buyer`, or the invitation is for another role |
| `SKIP` | The check of a signature needs more: see the line below it |

If the buyer named an execution in the invitations, or you want another name, set `RETIQO_EXECUTION=<name>` in all three `.env.<company>` files.
