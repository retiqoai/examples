<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# Payment run

A finance department pays its suppliers, with everything that goes wrong in one month. Eight agents share one execution, and the script checks at the end whether the money went where it should.

| Agent | Role | Writes | Does |
|---|---|---|---|
| Invoice intake | `intake` | what the vendor sent | registers each invoice |
| Matcher | `matcher` | `match` | compares it with the purchase order, the goods received and earlier invoices |
| Vendor desk | `vendor-desk` | `bankCheck`, the vendors | compares the bank account with the one on file, and calls back when it changed |
| Controller | `controller` | `approval` | approves what both found in order |
| CFO | `cfo` | `secondApproval` | signs above 50,000 EUR. Joins halfway and catches up from the shared state |
| Treasury A, Treasury B | `treasury` | `payment` | compete for the invoices that are ready, get a lease for each and tell the bank |
| Bank | `bank` | the payments | pays only against a lease, which it checks with the host's public keys |

All of them work on the same `Invoice` objects, but the contract lets each role write only its own fields. The host issues a lease for `pay_invoice` only to the role `treasury`, and only while the rule in [`schema.scd`](schema.scd) holds: matched, account confirmed, approved (twice above 50,000 EUR), claimed and not paid, and each of these steps by another agent.

## What happens

- Duplicates, over-billed orders and goods that never came arrive among the ordinary invoices.
- A fraudster writes "our bank account has changed". So does a vendor whose account really changed.
- Treasury A dies right after the bank paid, before it wrote that down, with two more invoices in its hands. When the host gives up on its connection, after about two minutes, Treasury B finishes the work and pays nothing twice.
- A vendor reports a break-in after the lease for its invoice was issued.
- At the end Treasury B acts as if an attacker had taken it over. It tries to approve an invoice, delete a record, get leases for bad invoices, reuse leases, divert a payment and register an invoice. Then it joins once more in the roles of its colleagues, makes up an invoice and ticks every box.

The agents follow fixed rules instead of asking a model. So the right result is known, and a failed check means that something is wrong with the host, the SDK or the example.

## Run it

It needs a RetiQo host, 8 agents and a contract: see [Running against a RetiQo host](../../README.md#running-against-a-retiqo-host). The bank's checks need `pip install "retiqo[verify]"`; without it, or if the host has no enclave, that check is reported as `SKIP`.

```bash
python examples/payment-run/main.py                  # about three and a half minutes
python examples/payment-run/main.py --invoices 500   # more objects
python examples/payment-run/main.py --runs 3         # three at once, with 8 agents each (24 tokens)
python examples/payment-run/main.py --keep           # stay connected afterwards, until Ctrl+C
python examples/payment-run/main.py --signer <PCR8>  # also require AWS's proof of the enclave that holds the lease key
```

To watch it, open the **Overview** page of the portal while it runs.

It ends with a list of checks and exits with 0 if none failed:

```
  PASS  The crashed agent's work was finished, and its last payment not repeated
        released after 111 s; 2 paid by the colleague, INV-0016 only noted
  PASS  Every invoice in order was paid
        71 of 71
  PASS  None was paid twice
        two agents wanted the same invoice 12 times
```

All agents run in one Python process, so with several runs or many invoices the times it reports say more about your computer than about the host.

## Get a lease to check yourself

```bash
python examples/payment-run/get_lease.py
```

Five agents take an invoice through its steps. The last one asks the host for a real lease, and the script prints its token, with the issuer, intent and scope to check it against. Paste them into the portal's *Verify a lease* page, or use `python -m retiqo.verify`. A lease is good for one minute; the script gets you a new one, uses it up or revokes it, so you can see it accepted and refused.

## Worth copying

- **Claim before you act.** Two agents that want the same invoice ask the host for the `payment` field. It gives it to one of them. Ask for one deciding field first: when two agents ask for several fields at once, each can get some.
- **Look for the result before repeating an action.** The agent that takes over first looks for a payment, because its colleague may have died after paying.
- **Let the contract say who does what.** Roles say who may write a field. But an agent can have several roles, and take another one each time it joins. Where a second pair of eyes is needed, `different_agents` in the lease rule asks for different agents, whatever their roles.
- **Check who wrote it.** The contract knows roles, not which agent is the real invoice intake. The bank does, so it also asks the host who registered the invoice.
- **Ask late, and give a lease back when something changes.** A lease that was issued stays valid until it is used, revoked or a minute old, even if the invoice is put on hold meanwhile.
