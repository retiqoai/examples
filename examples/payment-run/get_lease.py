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

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))

from retiqo import LeaseDenied  # noqa: E402
from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory  # noqa: E402
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory  # noqa: E402

from common.actor import MinimalActor  # noqa: E402
from common.runtime import Agent, ExecutionSession, close_online, issuer_of, resign  # noqa: E402

NAME = "Lease demo"
INTENT = "pay_invoice"
INVOICE = "INV-DEMO"
VALUES = {
    "invoiceNumber": "V-01/00001", "vendorId": "V-01", "poNumber": "PO-0001", "amount": "1200", "currency": "EUR",
    "match": "matched", "bankCheck": "confirmed", "approval": "approved", "payment": "claimed",
}


def copy(text: str) -> bool:
    """To the clipboard, on a Mac."""
    if not shutil.which("pbcopy"):
        return False
    return subprocess.run(["pbcopy"], input=text.encode()).returncode == 0


async def register_payable_invoice(rti) -> None:
    invoice_class = await rti.get_object_class_handle("ObjectRoot.Invoice")
    handles = {name: await rti.get_attribute_handle(name, invoice_class) for name in VALUES}
    await rti.publish_object_class(invoice_class, AttributeHandleSetFactory.create(list(handles.values())))
    invoice = await rti.register_object_instance(invoice_class, INVOICE)
    supplied = SuppliedAttributesFactory.create()
    for name, value in VALUES.items():
        supplied.add(handles[name], value.encode())
    await rti.update_attribute_values(invoice, supplied, b"")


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
    rti, transport, public_key = await session.connect(NAME)
    try:
        await rti.create_state_channel_execution(session.execution_name, session.settings.contract_id(session.example))
        await rti.join_state_channel_execution(NAME, session.execution_name, public_key, MinimalActor(NAME))
        await register_payable_invoice(rti)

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
        agent = Agent(NAME, None, rti, None, transport)
        await resign(agent)
        try:
            await rti.destroy_state_channel_execution(session.execution_name)
        except Exception:
            pass  # it was never created
        await close_online(agent)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
