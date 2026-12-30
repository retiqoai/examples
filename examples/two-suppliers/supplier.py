# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
A supplier's program. The buyer invited the supplier's company, which has its own account, agent and key.

    python examples/two-suppliers/supplier.py frames
    python examples/two-suppliers/supplier.py motors

It reads .env.frames or .env.motors (see configure.py), and nothing of the other companies.
"""
import argparse
import asyncio
import json
import sys
import time

from company import OTHER_CONTRACT, Member, Outsider, add_arguments, run

from retiqo import LeaseDenied
from retiqo.exceptions import ObjectAlreadyRegistered, StateChannelExecutionDoesNotExist


class NoBuyer(Exception):
    """The execution is left from an earlier run, or the buyer went away."""


class Supplier(Member):
    part = ""
    offer_class = ""
    price = 0
    earliest = ""

    def __init__(self) -> None:
        self.when, self.agreed = f"{self.part}Date", f"{self.part}Agreed"
        self.writes = {self.offer_class: ["unitPrice", "earliestDate"], "Order": [self.when, self.agreed],
                       "Delivery": ["part", "quantity", "shipped"]}
        super().__init__(f"{self.part.capitalize()} supplier")
        self.factory = Outsider(self, "start_production")

    async def wait_for_buyer(self, wait_minutes: float) -> None:
        """Join as soon as the buyer has opened the execution. One without a buyer is left from an earlier run."""
        deadline, told = time.monotonic() + wait_minutes * 60, False
        while True:
            try:
                await self.join_only_the_contract_we_accepted()
                if await self.buyer_is_here():
                    self.later(self.watch_buyer())
                    return
                await self.leave()
            except StateChannelExecutionDoesNotExist:
                pass
            if time.monotonic() > deadline:
                raise TimeoutError(f"the buyer did not open {self.execution} within {wait_minutes:g} minutes")
            if not told:
                self.say(f"waits for the buyer to open {self.execution}")
                told = True
            await asyncio.sleep(2)

    async def buyer_is_here(self) -> bool:
        return any(m["role"] == "buyer" for m in await self.members())

    async def watch_buyer(self) -> None:
        while await self.buyer_is_here():
            await asyncio.sleep(5)
        if not any(o.get("complete") == "yes" for o in self.state["Order"].values()):
            raise NoBuyer("the buyer left before the order was complete")

    async def take_part(self, wait_minutes: float) -> None:
        await self.refused("I cannot open an execution: that is for the company that hosts it", self.rti.create_state_channel_execution(
            f"{self.execution}-{self.part}", self.fingerprint), "Only agents of the company that hosts")
        self.producing = False
        while True:
            await self.wait_for_buyer(wait_minutes)
            try:
                return await self.deal(wait_minutes)
            except NoBuyer as exc:
                if self.producing:
                    raise
                self.say(f"{exc}. Leaves, and waits for the buyer to open a new one")
                await self.leave()
                await asyncio.sleep(2)

    async def deal(self, wait_minutes: float) -> None:
        self.say(f"joined as {self.me['company'] or 'a company without a name'}, in the role {self.role}")
        other = MotorSupplier if self.part == "frames" else FrameSupplier
        await self.cannot_read(f"I cannot see the price of the {other.part}", other.offer_class, "unitPrice")
        await self.cannot_write(f"I cannot confirm the {other.part}", "Order", f"{other.part}Agreed")

        name = await self.until(lambda: next(iter(self.state["Order"]), None), "the order", wait_minutes * 60)
        order = self.state["Order"][name]
        await self.until(lambda: order.get("quantity") and order.get("deliveryDate"), "the details of the order")
        await self.think()
        offer = f"OFFER-{self.part.upper()}"
        try:
            await self.register(self.offer_class, offer, unitPrice=self.price, earliestDate=self.earliest)
        except ObjectAlreadyRegistered:
            raise NoBuyer("this order has an offer of ours from an earlier run") from None
        self.say(f"offers {order['quantity']} {self.part} for {self.price} EUR apiece, from {self.earliest}")
        await self.take("Order", name, self.when, self.agreed)

        # The buyer waits for the other supplier's offer first
        await self.until(lambda: self.state[self.offer_class][offer].get("accepted") == "yes", "the buyer to accept", wait_minutes * 60)
        await self.refused("My factory gets no lease before all three companies have committed",
                           self.rti.request_lease("start_production", "", name), "", LeaseDenied)
        agreed_to = None
        while order.get("placed") != "yes":
            date = order["deliveryDate"]
            if date != agreed_to and date >= self.earliest:
                await self.think()
                await self.write("Order", name, **{self.when: date, self.agreed: "yes"})
                self.say(f"agrees to {date}")
                agreed_to = date
            await self.until(lambda: order.get("placed") == "yes" or order["deliveryDate"] != date, "the buyer to place the order")
        if order["deliveryDate"] != agreed_to:
            raise RuntimeError(f"the buyer placed the order for {order['deliveryDate']}, but {agreed_to} was agreed")
        await self.produce(name)

        delivery = f"DELIVERY-{self.part.upper()}"
        await self.register("Delivery", delivery, part=self.part, quantity=order["quantity"], shipped="yes")
        self.say(f"ships {order['quantity']} {self.part}")
        await self.until(lambda: self.state["Delivery"][delivery].get("paid") == "yes", "the payment")
        self.checks.check("The buyer confirmed the delivery and paid", self.state["Delivery"][delivery].get("received") == "yes")
        self.say("is paid")
        await self.until(lambda: order.get("complete") == "yes", "the end of the order")

    async def produce(self, name: str) -> None:
        """The factory starts on a lease alone. It has no RetiQo account and asks nobody but the host's public pages."""
        self.producing = True
        lease = json.loads(await self.rti.request_lease("start_production", "", name))
        checked = await self.factory.check(lease, name)
        self.checks.check("My factory starts on the lease alone", None if checked is None else checked.principal_id == self.me["company_id"],
                          self.factory.unable if checked is None else
                          f"it names {checked.principal_name or 'my company'} and the contract we accepted")
        what, reason = "It would not start on a lease from another contract", ""
        if checked is None:
            self.checks.check(what, None, self.factory.unable)
        else:
            from retiqo.verify import LeaseRejected
            try:
                await self.factory.check(lease, name, contract=OTHER_CONTRACT)
            except LeaseRejected as exc:
                reason = str(exc)
            self.checks.check(what, bool(reason), reason or "it was accepted")
        await self.rti.use_lease(lease["id"], lease["scope_hash"])
        self.say("the factory checked the lease and starts")
        await self.think()


class FrameSupplier(Supplier):
    company, role, part, offer_class = "frames", "frame-supplier", "frames", "FramesOffer"
    price, earliest = 640, "2027-02-22"


class MotorSupplier(Supplier):
    company, role, part, offer_class = "motors", "motor-supplier", "motors", "MotorsOffer"
    price, earliest = 985, "2027-03-12"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="A supplier, whose company the buyer invited")
    parser.add_argument("part", choices=["frames", "motors"], help="what your company supplies")
    add_arguments(parser)
    options = parser.parse_args()
    try:
        sys.exit(asyncio.run(run({"frames": FrameSupplier, "motors": MotorSupplier}[options.part](), options)))
    except KeyboardInterrupt:
        sys.exit(130)
