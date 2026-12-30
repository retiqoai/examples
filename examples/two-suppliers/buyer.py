# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
The buyer's program. The buyer's company hosts the execution: it wrote the contract and invited the two suppliers.

    python examples/two-suppliers/buyer.py

It reads .env.buyer (see configure.py), and waits for the suppliers' programs, which run wherever the suppliers run them.
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import date

from company import EARLIER_RUN, LOST_AGENT_SECONDS, Member, Outsider, add_arguments, run

from retiqo import LeaseDenied
from retiqo.exceptions import ActorsCurrentlyJoined, StateChannelExecutionAlreadyExists, StateChannelExecutionDoesNotExist

ORDER = "ORDER-1"
ITEM, QUANTITY, WISHED_DATE = "Pump skid", 40, date(2027, 3, 1)
MAX_PRICE = {"FramesOffer": 700, "MotorsOffer": 1100}
#: What each supplier offers and where it confirms: role -> (class of the offer, date, confirmation)
SUPPLIERS = {"frame-supplier": ("FramesOffer", "framesDate", "framesAgreed"),
             "motor-supplier": ("MotorsOffer", "motorsDate", "motorsAgreed")}


class Buyer(Member):
    company, role = "buyer", "buyer"
    writes = {"Order": ["item", "quantity", "deliveryDate", "placed", "complete"], "FramesOffer": ["accepted"],
              "MotorsOffer": ["accepted"], "Delivery": ["received", "paid"]}

    def __init__(self) -> None:
        super().__init__("Buyer")
        self.created = False
        self.bank = Outsider(self, "pay_supplier")
        self.paid = {}

    async def create(self) -> None:
        deadline, told = time.monotonic() + LOST_AGENT_SECONDS, False
        while not self.created:
            try:
                await self.rti.create_state_channel_execution(self.execution, self.env["RETIQO_CONTRACT_ID"])
                self.created = True
            except StateChannelExecutionAlreadyExists:
                # Left behind by a run that was cut off. The host lets nobody remove one that agents are in.
                try:
                    await self.rti.destroy_state_channel_execution(self.execution)
                except StateChannelExecutionDoesNotExist:
                    pass
                except ActorsCurrentlyJoined:
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"{self.execution} is running already. You can end it on the portal's Overview page") from None
                    if not told:
                        self.say(EARLIER_RUN)
                        told = True
                    await asyncio.sleep(5)

    async def take_part(self, wait_minutes: float) -> None:
        await self.create()
        await self.join_only_the_contract_we_accepted()
        self.say(f"{self.execution} is open")
        await self.register("Order", ORDER, item=ITEM, quantity=QUANTITY, deliveryDate=WISHED_DATE)
        self.say(f"asks for frames and motors for {QUANTITY} pump skids by {WISHED_DATE}, and waits for both suppliers")

        offers = await self.until(self.offers, "offers of both suppliers. Did they start supplier.py?", wait_minutes * 60)
        await self.look_who_is_here()
        await self.cannot_write("I cannot confirm for a supplier", "Order", "framesAgreed", "motorsAgreed")

        delivery = WISHED_DATE.isoformat()
        for role, (cls, name, offer) in offers.items():
            self.say(f"{role} offers {offer['unitPrice']} EUR apiece, from {offer['earliestDate']}")
            if float(offer["unitPrice"]) > MAX_PRICE[cls]:
                raise RuntimeError(f"{role} asks for more than this order allows")
            delivery = max(delivery, offer["earliestDate"])
        await self.think()
        await self.write("Order", ORDER, deliveryDate=delivery)
        for role, (cls, name, offer) in offers.items():
            await self.take(cls, name, "accepted")
            await self.write(cls, name, accepted="yes")
        self.say(f"accepts both and moves the delivery to {delivery}, when both can deliver")

        await self.until(lambda: all(self.order.get(agreed) == "yes" and self.order.get(when) == delivery
                                     for _, when, agreed in SUPPLIERS.values()), "both suppliers to agree to the date")
        await self.think()
        await self.write("Order", ORDER, placed="yes")
        self.say("both agree, so the order is placed")

        for _ in SUPPLIERS:
            name = await self.until(lambda: next((n for n, d in self.state["Delivery"].items()
                                                  if d.get("shipped") == "yes" and n not in self.paid), None), "the next delivery")
            await self.receive_and_pay(name)
        self.checks.check("Both suppliers delivered and were paid once", len(self.paid) == 2, ", ".join(self.paid))
        await self.write("Order", ORDER, complete="yes")
        self.say("the order is complete")

    @property
    def order(self):
        return self.state["Order"].get(ORDER, {})

    def offers(self):
        """Both offers, or None as long as one is missing."""
        found = {}
        for role, (cls, _, _) in SUPPLIERS.items():
            for name, offer in self.state[cls].items():
                if offer.get("unitPrice") and offer.get("earliestDate"):
                    found[role] = (cls, name, offer)
        return found if len(found) == len(SUPPLIERS) else None

    async def look_who_is_here(self) -> None:
        members = await self.members()
        companies = {m["role"]: m["company_id"] for m in members}
        self.checks.check("Three companies are here, one in each role", len(members) == 3 and len(set(companies.values())) == 3,
                          ", ".join(f"{m['role']}: {m['company'] or 'no name'}" for m in members))

    async def receive_and_pay(self, name: str) -> None:
        delivery = self.state["Delivery"][name]
        await self.take("Delivery", name, "received", "paid")
        await self.refused(f"I get no lease to pay for {delivery['part']} that have not arrived",
                           self.rti.request_lease("pay_supplier", "", name), "", LeaseDenied)
        await self.think()
        await self.write("Delivery", name, received="yes")
        self.say(f"{delivery['quantity']} {delivery['part']} arrived")
        await self.think()

        lease = json.loads(await self.rti.request_lease("pay_supplier", "", name))
        checked = await self.bank.check(lease, name)
        self.checks.check(f"The bank pays for {delivery['part']} on my lease alone",
                          None if checked is None else checked.principal_id == self.me["company_id"],
                          self.bank.unable if checked is None else f"it names {checked.principal_name or 'my company'} and the contract we agreed to")
        await self.rti.use_lease(lease["id"], lease["scope_hash"])
        await self.write("Delivery", name, paid="yes")
        self.paid[name] = lease["id"]
        self.say(f"{delivery['part']} are paid")
        await self.refused(f"I get no second lease to pay for {delivery['part']}",
                           self.rti.request_lease("pay_supplier", "", name), "", LeaseDenied)

    async def clean_up(self) -> None:
        """Only the company that hosts the execution can remove it, and only once everybody has left."""
        if not self.created:
            return
        await self.leave()
        for attempt in range(60):
            try:
                await self.rti.destroy_state_channel_execution(self.execution)
                return
            except StateChannelExecutionDoesNotExist:
                return
            except ActorsCurrentlyJoined:
                if attempt == 0:
                    self.say("waits for the suppliers to leave, to remove the execution")
                await asyncio.sleep(2)
            except Exception as exc:  # the connection may be the reason why the run ended
                print(f"could not remove {self.execution}: {exc}")
                break
        print(f"{self.execution} is still on the host. End it on the portal's Overview page, or the host does after 30 minutes without agents.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="The buyer, whose company hosts the execution")
    add_arguments(parser)
    try:
        sys.exit(asyncio.run(run(Buyer(), parser.parse_args())))
    except KeyboardInterrupt:
        sys.exit(130)
