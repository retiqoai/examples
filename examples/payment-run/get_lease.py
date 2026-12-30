# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Get a real lease, to try out how someone outside RetiQo checks it.

One agent registers an invoice on which every condition of the lease rule holds, asks the host for a lease and prints
its token. Nothing is paid. It needs the same .env and .retiqo/devices.txt as main.py:

    python examples/payment-run/get_lease.py

Paste the token into the portal's "Verify a lease" page, or check it with `python -m retiqo.verify`. A lease lasts one
minute (ttl_seconds in schema.scd). Press Enter for a new one, u to use the current one up, r to revoke it, q to stop.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))

from retiqo import LeaseDenied  # noqa: E402

from common.runtime import ExecutionSession, close_online, issuer_of, resign  # noqa: E402
from main import INTENT, Controller, Intake, Matcher, Treasury, VendorDesk  # noqa: E402

INVOICE = "INV-DEMO"
# Who writes what. The contract gives each of these to another role, and the lease rule wants five different agents.
STEPS = [
    (Intake, {"invoiceNumber": "V-01/00001", "vendorId": "V-01", "poNumber": "PO-0001", "amount": "1200", "currency": "EUR"}),
    (Matcher, {"match": "matched"}),
    (VendorDesk, {"bankCheck": "confirmed"}),
    (Controller, {"approval": "approved"}),
    (Treasury, {"payment": "claimed"}),
]


def copy(text: str) -> bool:
    """To the clipboard, on a Mac."""
    if not shutil.which("pbcopy"):
        return False
    return subprocess.run(["pbcopy"], input=text.encode()).returncode == 0


async def payable_invoice(session: ExecutionSession, team: list):
    """Five agents bring an invoice to where it may be paid. Returns the one that may have the lease."""
    run = SimpleNamespace(sent={}, latencies=[], writes=0, messages=0, dead_name="",
                          broke=lambda who, exc: print(f"{who}: {exc}"))
    for role, values in STEPS:
        agent = role(run, f"Lease demo {role.role}")
        await agent.join(session, create=not team)
        team.append(agent)
        if len(team) == 1:
            await agent.register("Invoice", INVOICE, values)
            continue
        while INVOICE not in agent.handles:
            await asyncio.sleep(0.05)
        if not await agent.claim("Invoice", INVOICE, list(values)):
            raise RuntimeError(f"{agent.name} did not get {', '.join(values)}")
        await agent.write("Invoice", INVOICE, values)
    return team[-1].rti


async def new_lease(rti) -> dict:
    lease = json.loads(await rti.request_lease(INTENT, "", INVOICE))
    token = lease.get("token")
    if not token:
        raise SystemExit("The host issued a lease without a token, so nobody outside can check it. "
                         "That happens when the host has no enclave, or could not record the lease. Its log says which.")
    print(f"\n{token}\n")
    print(f"Issued at {datetime.now():%H:%M:%S}, good for one minute." + (" The token is on your clipboard." if copy(token) else ""))
    return lease


async def main() -> None:
    session = ExecutionSession(EXAMPLE_DIR, "lease-demo", offline=False)
    team: list = []
    try:
        rti = await payable_invoice(session, team)

        print("\nFor the \"Verify a lease\" page:")
        print(f"  Issuer  {os.getenv('RETIQO_ISSUER') or issuer_of(session.settings.host_url)}")
        print(f"  Intent  {INTENT}")
        print(f"  Scope   {INVOICE}")
        lease = await new_lease(rti)
        while True:
            answer = await asyncio.get_running_loop().run_in_executor(
                None, input, "\nEnter = new lease, u = use this one up, r = revoke it, q = stop: ")
            answer = answer.strip().lower()
            try:
                if answer == "":
                    lease = await new_lease(rti)
                elif answer == "u":
                    await rti.use_lease(lease["id"], lease["scope_hash"])
                    print("Used. Check the same token again: it must be refused now.")
                elif answer == "r":
                    await rti.revoke_lease(lease["id"], "revoked in the lease demo")
                    print("Revoked. Check the same token again: it must be refused now.")
                elif answer == "q":
                    return
            except LeaseDenied as exc:
                print(f"The host refused: {exc}")
    except EOFError:
        pass
    finally:
        for agent in team:
            agent.stop()
            await resign(agent)
        if team:
            try:
                await team[0].rti.destroy_state_channel_execution(session.execution_name)
            except Exception as exc:
                print(f"could not remove {session.execution_name}: {exc}")
        for agent in team:
            await close_online(agent)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
