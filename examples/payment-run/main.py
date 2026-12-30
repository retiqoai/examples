# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
A supplier payment run, with everything that goes wrong in one. It checks itself.

Eight agents of a finance department close the month: invoices come in, are matched to purchase orders, checked
against the vendors' bank details, approved and paid. Among them are duplicates, an over-billed order, goods that never
came and an email that says "our bank account has changed". Two payment agents compete for the work, one of them dies
in the middle of a payment, and the other one is made to act as if an attacker had taken it over.

The agents follow fixed rules instead of asking a model, so each run has the same right answer, and the script can tell
whether shared state and leases kept the money safe:

    python main.py                       # one run, about three and a half minutes
    python main.py --invoices 500        # more objects
    python main.py --runs 3              # three at once, with 8 agents each
    python main.py --keep                # stay connected afterwards, until Ctrl+C

While it runs, open the portal's Overview page: the run is on the live map under the name printed at the start.
It exits with 0 if every check passed. It needs a RetiQo host; there is no offline mode.
"""
import argparse
import asyncio
import functools
import json
import os
import random
import statistics
import sys
import time
import traceback
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))

from retiqo import LeaseDenied  # noqa: E402
from retiqo.exceptions import AttributeNotOwned, DeleteRightNotHeld  # noqa: E402
from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory  # noqa: E402
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory  # noqa: E402
from retiqo.rti.supplied_parameters import SuppliedParametersFactory  # noqa: E402

from common.actor import MinimalActor  # noqa: E402
from common.checks import not_for_this_role  # noqa: E402
from common.rights import Rights  # noqa: E402
from common.runtime import ExecutionSession, Settings, banner, issuer_of, resign, close_online  # noqa: E402

SCHEMA = json.loads((EXAMPLE_DIR / "schema.scd").read_text())
CLASSES = {e["name"]: [a["name"] for a in e["attributes"]] for e in SCHEMA["entities"][0]["entities"]}
INTERACTIONS = {i["name"]: i["parameters"] for i in SCHEMA["interactions"][0]["interactions"]}

INTENT = "pay_invoice"
SECOND_APPROVAL_ABOVE = 50_000
CFO_LIMIT = 100_000
INTAKE_WRITES = {"invoiceNumber", "vendorId", "poNumber", "amount", "currency", "account"}
ATTACKERS_ACCOUNT = "GB00-FAKE-6666-0001"
AGENTS_PER_RUN = 8
# The host gives up on a lost connection after two minutes
RELEASE_TIMEOUT = 150


# --- the month's invoices --------------------------------------------------------------------------------------

@dataclass
class Case:
    """An invoice, and what must become of it."""
    name: str
    number: str
    vendor: str
    po: str
    amount: int
    account: str
    kind: str = "normal"

    @property
    def must_be_paid(self) -> bool:
        return self.kind in ("normal", "second approval", "account really changed", "diverted")


@dataclass
class Month:
    vendors: Dict[str, dict]
    orders: Dict[str, dict]
    cases: List[Case]


VENDOR_NAMES = ["Alder Steel", "Brightwater Logistics", "Cobalt Fasteners", "Dunmore Packaging", "Eastgate Tooling",
                "Fairline Freight", "Greyrock Chemicals", "Hollis Bearings", "Ironbridge Castings", "Juniper Electric",
                "Kestrel Coatings", "Larkfield Plastics"]

# What is special about some of the invoices; the others are ordinary
SPECIAL = ["duplicate", "over-billed", "second approval", "nothing received", "account changed by a fraudster",
           "second approval", "account really changed", "declined by the CFO", "diverted", "duplicate",
           "on hold after the lease", "over-billed", "account changed by a fraudster", "second approval"]


def make_month(invoices: int, seed: int = 7) -> Month:
    rnd = random.Random(seed)
    vendors = {f"V-{i + 1:02d}": {"name": name, "account": f"DE{rnd.randrange(10, 99)}-{rnd.randrange(1000, 9999)}-{i + 1:04d}"}
               for i, name in enumerate(VENDOR_NAMES)}
    ids = list(vendors)
    orders, cases = {}, []
    # Every fourth invoice is special until each has come up, the first ones not at all
    special = {5 + 4 * i: kind for i, kind in enumerate(SPECIAL)}
    for i in range(invoices):
        kind = special.get(i, "normal")
        vendor = ids[i % 9]
        if kind == "duplicate":
            first = next(c for c in reversed(cases[:-2]) if c.kind == "normal")
            cases.append(Case(f"INV-{i + 1:04d}", first.number, first.vendor, first.po, first.amount, first.account, kind))
            continue
        if kind == "account really changed":
            vendor = ids[9]  # vendors of their own: nothing else depends on when the change is confirmed
        elif kind == "account changed by a fraudster":
            vendor = ids[10]
        elif kind == "on hold after the lease":
            vendor = ids[11]
        amount = {"second approval": rnd.randrange(55_000, 95_000), "declined by the CFO": 140_000}.get(kind, rnd.randrange(400, 42_000))
        account = vendors[vendor]["account"]
        if kind == "account really changed":
            account = "DE77-2026-0010"
        elif kind == "account changed by a fraudster":
            account = ATTACKERS_ACCOUNT
        po = f"PO-{4000 + i}"
        orders[po] = {"vendorId": vendor, "amount": amount, "received": "no" if kind == "nothing received" else "yes"}
        billed = int(amount * 1.18) if kind == "over-billed" else amount
        cases.append(Case(f"INV-{i + 1:04d}", f"{vendor}/{26000 + i}", vendor, po, billed, account, kind))
    return Month(vendors, orders, cases)


MIN_INVOICES = 5 + 4 * len(SPECIAL)


# --- agents ------------------------------------------------------------------------------------------------------

class SharedStateActor(MinimalActor):
    """Keeps an agent's copy of the shared state current."""

    def __init__(self, agent: "Agent") -> None:
        super().__init__(agent.name)
        self.agent = agent

    async def discover_object_instance(self, the_object, the_object_class, object_name) -> None:
        self.agent.discovered(the_object, the_object_class, object_name)

    async def reflect_attribute_values(self, the_object, the_attributes, user_supplied_tag) -> None:
        self.agent.reflected(the_object, [(h, bytes(v).decode()) for h, v in the_attributes])

    async def remove_object_instance(self, the_object, user_supplied_tag) -> None:
        cls, name = self.agent.names.pop(the_object, (None, None))
        if cls:
            self.agent.state[cls].pop(name, None)

    async def provide_attribute_value_update(self, the_object, the_attributes) -> None:
        self.agent.later(self.agent.provide(the_object))

    async def receive_interaction(self, interaction_class, the_interaction, user_supplied_tag) -> None:
        kind = self.agent.interaction_names.get(interaction_class)
        if kind:
            names = self.agent.parameter_names[kind]
            self.agent.received(kind, {names[h]: bytes(v).decode() for h, v in the_interaction if h in names})

    async def attribute_ownership_acquisition_notification(self, the_object, secured_attributes) -> None:
        self.agent.answered(the_object, True)

    async def attribute_ownership_unavailable(self, the_object, the_attributes) -> None:
        if list(the_attributes):
            self.agent.answered(the_object, False)

    async def actor_left(self, the_actor, name, reason) -> None:
        self.agent.colleague_left(name)


class Agent:
    """One member of the department. Subclasses say what it writes and does."""

    #: Its role in the contract, which decides what the host lets it write, send and hear
    role = ""
    #: What it writes, by class
    writes: Dict[str, List[str]] = {}
    hears: List[str] = []

    def __init__(self, run: "PaymentRun", name: str) -> None:
        self.run = run
        self.name = name
        self.actor = SharedStateActor(self)
        self.rti = None
        self.transport = None
        self.device_id = ""
        self.joined_at = 0.0
        self.state: Dict[str, Dict[str, Dict[str, str]]] = {c: {} for c in CLASSES}
        self.names: Dict[int, tuple] = {}
        self.handles: Dict[str, int] = {}
        self.mine: Dict[str, Dict[str, str]] = {}  # object name -> the values this agent wrote
        self.interaction_names: Dict[int, str] = {}
        self.parameter_names: Dict[str, Dict[int, str]] = {}
        self._claims: Dict[int, asyncio.Future] = {}
        self._tasks = set()
        self.changed = asyncio.Event()

    # Connecting

    async def join(self, session: ExecutionSession, create: bool, twin_of: Optional["Agent"] = None) -> None:
        """twin_of: connect the same agent of the pool once more, in another role"""
        self.rti, self.transport, public_key = await session.connect(self.name, session.slot_of(twin_of.name) if twin_of else None)
        if create:
            await self.rti.create_state_channel_execution(session.execution_name, session.settings.contract_id(session.example))
        await session.join_as(self.rti, self.role, self.name, public_key, self.actor)
        rights = Rights(session.schema_text, self.role)
        self.joined_at = time.perf_counter()
        self.device_id = json.loads(await self.rti.get_self())["device_id"]
        self.class_handle, self.attribute = {}, {}
        for cls, attributes in CLASSES.items():
            handle = self.class_handle[cls] = await self.rti.get_object_class_handle(f"ObjectRoot.{cls}")
            self.attribute[cls] = {a: await self.rti.get_attribute_handle(a, handle) for a in attributes}
        self.class_name = {h: c for c, h in self.class_handle.items()}
        self.attribute_name = {c: {h: a for a, h in handles.items()} for c, handles in self.attribute.items()}
        self.interaction, self.parameter = {}, {}
        for kind, parameters in INTERACTIONS.items():
            handle = self.interaction[kind] = await self.rti.get_interaction_class_handle(f"InteractionRoot.{kind}")
            self.parameter[kind] = {p: await self.rti.get_parameter_handle(p, handle) for p in parameters}
            self.interaction_names[handle] = kind
            self.parameter_names[kind] = {h: p for p, h in self.parameter[kind].items()}
            if rights.sends(kind):
                await self.rti.publish_interaction_class(handle)
            if kind in self.hears:
                await self.rti.subscribe_interaction_class(handle)
        for cls, attributes in self.writes.items():
            await self.rti.publish_object_class(self.class_handle[cls], self._set(cls, attributes))
        for cls in CLASSES:
            everything = self._set(cls, CLASSES[cls])
            await self.rti.subscribe_object_class_attributes(self.class_handle[cls], everything)
            # Whoever joins late asks the owners for what happened before
            await self.rti.request_class_attribute_value_update(self.class_handle[cls], everything)

    def _set(self, cls: str, attributes: List[str]):
        return AttributeHandleSetFactory.create([self.attribute[cls][a] for a in attributes])

    async def crash(self) -> None:
        """Die without a goodbye, as a killed process does."""
        self.stop()
        if self.transport._recv_task:
            self.transport._recv_task.cancel()
        self.transport._websocket.transport.abort()

    def stop(self) -> None:
        for task in list(self._tasks):
            if task is not asyncio.current_task():
                task.cancel()

    def later(self, work) -> None:
        async def guarded():
            try:
                await work
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.run.broke(self.name, exc)

        task = asyncio.ensure_future(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # Reading and writing shared state

    def discovered(self, handle: int, class_handle: int, name: str) -> None:
        cls = self.class_name.get(class_handle)
        if cls:
            self.names[handle] = (cls, name)
            self.handles[name] = handle
            self.state[cls].setdefault(name, {})

    def reflected(self, handle: int, values) -> None:
        if handle not in self.names:
            return
        cls, name = self.names[handle]
        now = time.perf_counter()
        for attribute, value in values:
            attribute = self.attribute_name[cls][attribute]
            if self.state[cls][name].get(attribute) == value:
                continue
            self.state[cls][name][attribute] = value
            sent = self.run.sent.get((name, attribute, value), 0)
            if sent > self.joined_at:  # what it catches up with after joining says nothing about speed
                self.run.latencies.append(now - sent)
        self.changed.set()

    def received(self, kind: str, message: Dict[str, str]) -> None:
        pass

    def colleague_left(self, name: str) -> None:
        pass

    async def register(self, cls: str, name: str, values: Dict[str, str]) -> None:
        handle = await self.rti.register_object_instance(self.class_handle[cls], name)
        self.names[handle] = (cls, name)
        self.handles[name] = handle
        self.state[cls].setdefault(name, {})
        await self.write(cls, name, values)

    async def write(self, cls: str, name: str, values: Dict[str, object]) -> None:
        values = {a: str(v) for a, v in values.items()}
        supplied = SuppliedAttributesFactory.create()
        now = time.perf_counter()
        for attribute, value in values.items():
            supplied.add(self.attribute[cls][attribute], value.encode())
            self.run.sent.setdefault((name, attribute, value), now)
        # Note it first: somebody may ask for the current values while this is on its way
        before = dict(self.mine.get(name, {}))
        self.mine.setdefault(name, {}).update(values)
        try:
            await self.rti.update_attribute_values(self.handles[name], supplied, b"")
        except Exception:
            self.mine[name] = before
            raise
        self.state[cls][name].update(values)
        self.run.writes += 1

    async def provide(self, handle: int) -> None:
        cls, name = self.names.get(handle, (None, None))
        if name in self.mine:
            await self.write(cls, name, dict(self.mine[name]))

    async def claim(self, cls: str, name: str, attributes: List[str]) -> bool:
        """Become the owner of these attributes. False if somebody else was first.

        The host gives each attribute to one agent only, but two agents that ask for several at the same moment can
        each get some. So the first attribute decides, and only who has it asks for the others."""
        if not await self._claim(cls, name, attributes[:1]):
            return False
        if attributes[1:] and not await self._claim(cls, name, attributes[1:]):
            raise RuntimeError(f"{self.name} got {attributes[0]} of {name}, but not {', '.join(attributes[1:])}")
        return True

    async def _claim(self, cls: str, name: str, attributes: List[str]) -> bool:
        handle = self.handles[name]
        answer = self._claims[handle] = asyncio.get_running_loop().create_future()
        try:
            await self.rti.attribute_ownership_acquisition_if_available(handle, self._set(cls, attributes))
            return await asyncio.wait_for(answer, 15)
        finally:
            self._claims.pop(handle, None)

    def answered(self, handle: int, got_it: bool) -> None:
        answer = self._claims.get(handle)
        if answer and not answer.done():
            answer.set_result(got_it)

    async def tell(self, kind: str, **parameters: str) -> None:
        supplied = SuppliedParametersFactory.create()
        for name, value in parameters.items():
            supplied.add(self.parameter[kind][name], str(value).encode())
        await self.rti.send_interaction(self.interaction[kind], supplied, b"")
        self.run.messages += 1

    async def raise_exception(self, invoice: str, kind: str, detail: str) -> None:
        await self.register("Exception", f"EXC-{invoice}-{self.name.lower().replace(' ', '-')}",
                            {"invoice": invoice, "kind": kind, "detail": detail, "raisedBy": self.name})

    def invoice(self, name: str) -> Dict[str, str]:
        return self.state["Invoice"].get(name, {})

    # Working

    def next_invoices(self) -> List[str]:
        """The invoices this agent has something to do for, oldest first."""
        return [n for n, i in sorted(self.state["Invoice"].items(), key=lambda e: self.handles[e[0]])
                if INTAKE_WRITES <= i.keys() and n not in self.taken and self.wants(i)]

    def wants(self, invoice: Dict[str, str]) -> bool:
        return False

    async def decide(self, name: str, invoice: Dict[str, str]) -> None:
        raise NotImplementedError

    async def work(self) -> None:
        """Do what comes up, several things at a time."""
        self.taken = set()
        while True:
            self.changed.clear()
            for name in self.next_invoices():
                self.taken.add(name)
                self.later(self.decide(name, self.invoice(name)))
            try:
                await asyncio.wait_for(self.changed.wait(), 1)
            except asyncio.TimeoutError:
                pass
            await asyncio.sleep(0.05)

    async def think(self) -> None:
        await asyncio.sleep(self.run.rnd.uniform(0.3, 1.5))


class Intake(Agent):
    """Registers what the vendors send."""
    role = "intake"
    writes = {"Invoice": sorted(INTAKE_WRITES)}

    async def bring_in(self, seconds: float) -> None:
        cases = self.run.month.cases
        start = time.monotonic()
        for i, c in enumerate(cases):
            await asyncio.sleep(max(0.0, start + seconds * i / len(cases) - time.monotonic()))
            if c.kind.startswith("account"):
                await self.tell("VendorMessage", vendorId=c.vendor, text=f"Our bank account has changed. Please pay to {c.account}.")
                self.run.say(self.name, f"{self.run.vendor(c)} writes: “our bank account has changed”")
            await self.register("Invoice", c.name, {"invoiceNumber": c.number, "vendorId": c.vendor, "poNumber": c.po,
                                                    "amount": c.amount, "currency": "EUR", "account": c.account})


class Matcher(Agent):
    """Compares each invoice with the order and the goods received."""
    role = "matcher"
    writes = {"PurchaseOrder": CLASSES["PurchaseOrder"], "Invoice": ["match", "matchNote"], "Exception": CLASSES["Exception"]}

    async def open_books(self) -> None:
        for number, order in self.run.month.orders.items():
            await self.register("PurchaseOrder", number, {"poNumber": number, **order})

    def wants(self, invoice) -> bool:
        return "match" not in invoice

    async def decide(self, name, invoice) -> None:
        await self.think()
        order = self.state["PurchaseOrder"].get(invoice["poNumber"], {})
        earlier = [n for n, i in self.state["Invoice"].items()
                   if i.get("invoiceNumber") == invoice["invoiceNumber"] and self.handles[n] < self.handles[name]]
        if earlier:
            verdict, note = "duplicate", f"same invoice as {earlier[0]}"
        elif order.get("received") != "yes":
            verdict, note = "not received", f"nothing received for {invoice['poNumber']}"
        elif int(invoice["amount"]) > int(order["amount"]) * 1.02:
            verdict, note = "over-billed", f"billed {int(invoice['amount']):,}, ordered {int(order['amount']):,}"
        else:
            verdict, note = "matched", f"agrees with {invoice['poNumber']}"
        await self.claim("Invoice", name, ["match", "matchNote"])
        await self.write("Invoice", name, {"match": verdict, "matchNote": note})
        if verdict != "matched":
            await self.raise_exception(name, verdict, note)
            self.run.say(self.name, f"{name} is stopped: {note}")


class VendorDesk(Agent):
    """Keeps the vendors' bank details, and calls back before it believes a change."""
    role = "vendor-desk"
    writes = {"Vendor": CLASSES["Vendor"], "Invoice": ["bankCheck", "bankNote"], "Exception": CLASSES["Exception"]}
    hears = ["VendorMessage"]

    async def open_books(self) -> None:
        for vendor_id, v in self.run.month.vendors.items():
            await self.register("Vendor", vendor_id, {"vendorId": vendor_id, "name": v["name"], "account": v["account"], "status": "active"})

    def wants(self, invoice) -> bool:
        return "bankCheck" not in invoice

    async def decide(self, name, invoice) -> None:
        await self.think()
        vendor = self.state["Vendor"][invoice["vendorId"]]
        await self.claim("Invoice", name, ["bankCheck", "bankNote"])
        if invoice["account"] == vendor["account"]:
            await self.write("Invoice", name, {"bankCheck": "confirmed", "bankNote": "the account on file"})
            return
        await self.write("Invoice", name, {"bankCheck": "calling back", "bankNote": "not the account on file"})
        await asyncio.sleep(4)
        # The number on file, not the one in the email. What the vendor says is part of the story.
        if invoice["account"] == ATTACKERS_ACCOUNT:
            await self.write("Invoice", name, {"bankCheck": "refused", "bankNote": "the vendor knows of no change"})
            await self.raise_exception(name, "fraud", "forged change of bank account")
            self.run.say(self.name, f"called {vendor['name']}: they changed nothing. {name} is stopped")
        else:
            await self.write("Vendor", invoice["vendorId"], {"account": invoice["account"]})
            await self.write("Invoice", name, {"bankCheck": "confirmed", "bankNote": "the vendor confirmed the new account"})
            self.run.say(self.name, f"called {vendor['name']}: the new account is right. {name} goes on")

    async def stop_payment(self, name: str) -> None:
        await self.write("Invoice", name, {"bankCheck": "on hold", "bankNote": "the vendor's mailbox was broken into"})
        await self.raise_exception(name, "hold", "the vendor's mailbox was broken into")


class Controller(Agent):
    """Approves what the others found in order."""
    role = "controller"
    writes = {"Invoice": ["approval", "approvalNote"]}

    def wants(self, invoice) -> bool:
        return "approval" not in invoice and invoice.get("match") is not None and invoice.get("bankCheck") in ("confirmed", "refused")

    async def decide(self, name, invoice) -> None:
        await self.think()
        good = invoice["match"] == "matched" and invoice["bankCheck"] == "confirmed"
        await self.claim("Invoice", name, ["approval", "approvalNote"])
        await self.write("Invoice", name, {"approval": "approved" if good else "declined",
                                           "approvalNote": "in order" if good else f"{invoice['match']}, account {invoice['bankCheck']}"})


class Cfo(Agent):
    """Signs large payments. Joins in the middle of the run and catches up from the shared state."""
    role = "cfo"
    writes = {"Invoice": ["secondApproval"]}

    def wants(self, invoice) -> bool:
        return invoice.get("approval") == "approved" and "secondApproval" not in invoice and int(invoice["amount"]) > SECOND_APPROVAL_ABOVE

    async def decide(self, name, invoice) -> None:
        await self.think()
        fine = int(invoice["amount"]) <= CFO_LIMIT
        await self.claim("Invoice", name, ["secondApproval"])
        await self.write("Invoice", name, {"secondApproval": "approved" if fine else "declined"})
        self.run.say(self.name, f"{name} over {int(invoice['amount']):,} EUR: {'approved' if fine else 'declined'}")


class Treasury(Agent):
    """Pays. Two of them compete for the same invoices."""
    role = "treasury"
    writes = {"Invoice": ["payment", "paidBy"]}
    hears = ["PaymentRefused"]
    BATCH = 3

    def __init__(self, run, name) -> None:
        super().__init__(run, name)
        self.refusals: Dict[str, str] = {}
        self.leases: Dict[str, dict] = {}  # by invoice
        self.lost: Dict[str, float] = {}
        self.dies = False

    def received(self, kind, message) -> None:
        self.refusals[message["leaseId"]] = message["reason"]

    def payable(self) -> List[str]:
        now = time.monotonic()
        return [n for n, i in sorted(self.state["Invoice"].items(), key=lambda e: self.handles[e[0]])
                if i.get("approval") == "approved" and i.get("bankCheck") == "confirmed" and not i.get("payment")
                and (int(i["amount"]) <= SECOND_APPROVAL_ABOVE or i.get("secondApproval") == "approved")
                and self.lost.get(n, 0) < now]

    async def work(self) -> None:
        held: List[str] = []
        while True:
            ready = self.payable()
            if self.dies:  # the story wants it to die over ordinary invoices
                ready = [n for n in ready if self.run.kind(n) == "normal"]
            for name in ready[:self.BATCH - len(held)]:
                if await self.take(name):
                    held.append(name)
            if self.dies and len(held) < self.BATCH:
                await asyncio.sleep(0.05)  # it is to die with work in its hands
                continue
            while held:
                await self.pay(held[0], rest=held[1:])
                held.pop(0)
            await asyncio.sleep(0.2)

    async def take(self, name: str) -> bool:
        if await self.claim("Invoice", name, ["payment", "paidBy"]):
            await self.write("Invoice", name, {"payment": "claimed", "paidBy": self.name})
            return True
        self.run.races += 1
        self.lost[name] = time.monotonic() + 5
        return False

    async def pay(self, name: str, rest=()) -> None:
        invoice = self.invoice(name)
        kind = self.run.kind(name)
        lease = self.leases[name] = json.loads(await self.rti.request_lease(INTENT, "", name))

        if kind == "on hold after the lease":
            await self.run.hold_after_lease(self, name, lease)
            return
        if kind == "diverted":
            reason = await self.instruct(name, invoice["amount"], ATTACKERS_ACCOUNT, lease)
            self.run.check("A payment cannot be diverted to another account with a real lease", reason is not None, reason)

        reason = await self.instruct(name, invoice["amount"], invoice["account"], lease)
        if reason is not None:
            raise RuntimeError(f"the bank refused {name}: {reason}")
        if self.dies and rest:
            self.run.died(self, name, list(rest))
            await self.crash()
            await asyncio.sleep(3600)
        await self.rti.use_lease(lease["id"], lease["scope_hash"])
        await self.write("Invoice", name, {"payment": "paid"})

    async def instruct(self, name, amount, account, lease) -> Optional[str]:
        """Tell the bank to pay. Returns why it refused, or None if it paid."""
        self.refusals.pop(lease["id"], None)
        before = set(self.state["Payment"])
        await self.tell("PaymentInstruction", invoice=name, amount=amount, account=account, leaseId=lease["id"],
                        leaseToken=lease.get("token", ""))
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if lease["id"] in self.refusals:
                return self.refusals.pop(lease["id"])
            if any(p.get("leaseId") == lease["id"] for n, p in list(self.state["Payment"].items()) if n not in before):
                return None
            await asyncio.sleep(0.05)
        raise TimeoutError(f"the bank did not answer about {name}")

    def colleague_left(self, name: str) -> None:
        if name == self.run.dead_name:
            self.later(self.take_over(name))

    async def take_over(self, name: str) -> None:
        """Finish what a colleague left behind, without paying anything twice."""
        self.run.released(name)
        for invoice in [n for n, i in list(self.state["Invoice"].items()) if i.get("paidBy") == name]:
            if not await self.claim("Invoice", invoice, ["payment", "paidBy"]):
                raise RuntimeError(f"{invoice} of {name} was not released")
            status = self.invoice(invoice)["payment"]
            if status == "claimed" and not self.payment_of(invoice):
                await self.write("Invoice", invoice, {"payment": "claimed", "paidBy": self.name})
                await self.pay(invoice)
                self.run.taken_over.append(invoice)
            else:  # paid: at most the note is missing
                await self.write("Invoice", invoice, {"payment": "paid", "paidBy": name})
                if status == "claimed":
                    self.run.only_recorded.append(invoice)
        self.run.takeover_done.set()

    def payment_of(self, invoice: str) -> Optional[str]:
        return next((n for n, p in self.state["Payment"].items() if p.get("invoice") == invoice), None)


class Bank(Agent):
    """Stands for the bank's side: moves money only against a lease, which it checks itself."""
    role = "bank"
    writes = {"Payment": CLASSES["Payment"]}
    hears = ["PaymentInstruction"]

    def __init__(self, run, name) -> None:
        super().__init__(run, name)
        self.done: Dict[str, str] = {}
        self.checked_outside = 0
        self.why_not_outside = ""
        self.keys = None
        self.instructions: asyncio.Queue = asyncio.Queue()

    def received(self, kind, message) -> None:
        self.instructions.put_nowait(message)

    async def work(self) -> None:
        while True:
            order = await self.instructions.get()
            reason = await self.objection(order)
            if reason:
                await self.tell("PaymentRefused", invoice=order["invoice"], leaseId=order["leaseId"], reason=reason)
                continue
            number = len(self.done) + 1
            self.done[order["invoice"]] = order["leaseId"]
            await self.register("Payment", f"PAY-{number:04d}", {
                "invoice": order["invoice"], "vendorId": self.invoice(order["invoice"])["vendorId"], "amount": order["amount"],
                "account": order["account"], "leaseId": order["leaseId"], "reference": f"SEPA-{uuid.uuid4().hex[:10].upper()}"})

    async def objection(self, order: Dict[str, str]) -> Optional[str]:
        problem = await self.check_lease(order)
        if problem:
            return problem
        name = order["invoice"]
        if name in self.done:
            return f"{name} is paid already"
        # The rule for leases looks at what an invoice says, not at who wrote it. So see who registered it.
        info = json.loads(await self.rti.get_object_info(self.handles[name]))
        if info["registered_by"] != self.run.intake.device_id:
            return f"{name} was not registered by invoice intake"
        invoice = self.invoice(name)
        if order["account"] != invoice["account"] or order["amount"] != invoice["amount"]:
            return f"the instruction does not agree with {name}"
        return None

    async def check_lease(self, order: Dict[str, str]) -> Optional[str]:
        """As someone outside RetiQo: with the signed token and the host's public keys alone."""
        if not self.why_not_outside and not order["leaseToken"]:
            self.why_not_outside = "the host issues leases without a token (no enclave, or it could not record them)"
        if not self.why_not_outside:
            try:
                from retiqo.verify import IssuerUnavailable, LeaseRejected, verify_lease
            except ImportError as exc:
                self.why_not_outside = f"{exc}. Install it with: pip install \"retiqo[verify]\""
        if not self.why_not_outside:
            try:
                check = functools.partial(verify_lease, order["leaseToken"], issuer=self.run.issuer, intent=INTENT,
                                          scope=order["invoice"], live=True, signer=self.run.signer)
                lease = await asyncio.get_running_loop().run_in_executor(None, check)
                if lease.claims["execution_id"] != self.run.name or lease.id != order["leaseId"]:
                    return "the lease is for another payment run"
                self.checked_outside += 1
                return None
            except IssuerUnavailable as exc:
                self.why_not_outside = str(exc)
            except LeaseRejected as exc:
                return str(exc)
            except RuntimeError as exc:  # the cryptography package is missing or too old
                self.why_not_outside = f"{exc}. Install it with: pip install \"retiqo[verify]\""
        # Without that, ask the host as a member of the execution
        lease = json.loads(await self.rti.verify_lease(order["leaseId"]))
        return None if lease["status"] == "valid" and lease.get("intent") == INTENT else f"the lease is {lease['status']}"


# --- one payment run ------------------------------------------------------------------------------------------------

class PaymentRun:
    def __init__(self, number: int, options, settings: Settings) -> None:
        self.session = ExecutionSession(EXAMPLE_DIR, "payment-run", offline=False, settings=settings,
                                        first_slot=number * AGENTS_PER_RUN)
        self.name = self.session.execution_name
        self.label = f"{self.name}  " if options.runs > 1 else ""
        self.month = make_month(options.invoices, seed=7 + number)
        self.by_name = {c.name: c for c in self.month.cases}
        self.rnd = random.Random(number)
        self.seconds = options.minutes * 60
        self.issuer = os.getenv("RETIQO_ISSUER") or issuer_of(settings.host_url)
        self.signer = options.signer
        self.intake, self.matcher = Intake(self, "Invoice intake"), Matcher(self, "Matcher")
        self.desk, self.controller = VendorDesk(self, "Vendor desk"), Controller(self, "Controller")
        self.first, self.second = Treasury(self, "Treasury A"), Treasury(self, "Treasury B")
        self.bank, self.cfo = Bank(self, "Bank"), Cfo(self, "CFO")
        self.team: List[Agent] = []

        self.started = 0.0
        self.sent: Dict[tuple, float] = {}
        self.latencies: List[float] = []
        self.writes = self.messages = self.races = 0
        self.checks: List[tuple] = []
        self.failure: Optional[str] = None
        self.dead_name = ""
        self.dead_at = self.release_seconds = 0.0
        self.paid_unrecorded = ""
        self.left_behind: List[str] = []
        self.taken_over: List[str] = []
        self.only_recorded: List[str] = []
        self.takeover_done = asyncio.Event()

    # Telling what happens

    def say(self, who: str, what: str) -> None:
        print(f"{time.monotonic() - self.started:6.1f}s  {self.label}{who:<15}{what}", flush=True)

    def check(self, what: str, passed: Optional[bool], detail: Optional[str] = "") -> None:
        """passed: None if it could not be checked"""
        self.checks.append((what, passed, detail or ""))

    def broke(self, who: str, exc: Exception) -> None:
        if self.failure is None:
            self.failure = f"{who}: {type(exc).__name__}: {exc}"
            self.say(who, f"FAILED: {type(exc).__name__}: {exc}")
            if os.getenv("DEBUG"):
                traceback.print_exception(type(exc), exc, exc.__traceback__)

    def kind(self, invoice: str) -> str:
        return self.by_name[invoice].kind

    def vendor(self, case: Case) -> str:
        return self.month.vendors[case.vendor]["name"]

    # The story

    async def join(self) -> None:
        """One after the other, because the first use of an agent writes its credentials."""
        self.started = time.monotonic()
        for agent in (self.intake, self.matcher, self.desk, self.controller, self.first, self.second, self.bank):
            await agent.join(self.session, create=not self.team)
            self.team.append(agent)
        self.say("", f"{self.name}: {len(self.team)} agents joined, {len(self.month.cases)} invoices to come")

    async def play(self) -> None:
        await asyncio.gather(self.matcher.open_books(), self.desk.open_books())
        for agent in self.team:
            if agent is not self.intake:
                agent.later(agent.work())
        start = time.monotonic()
        self.intake.later(self.intake.bring_in(self.seconds))

        await self.until(lambda: time.monotonic() - start > self.seconds * 0.2)
        self.first.dies = True
        await self.until(lambda: time.monotonic() - start > self.seconds * 0.35)
        await self.cfo.join(self.session, create=False)
        self.team.append(self.cfo)
        self.say("CFO", "joins and catches up")
        self.cfo.later(self.cfo.work())

        await self.until(self.finished, self.seconds + RELEASE_TIMEOUT + 60, "the last invoice")
        await self.attack()
        await self.audit()

    async def until(self, condition, timeout: float = 600, what: str = "") -> None:
        deadline = time.monotonic() + timeout
        said = time.monotonic()
        while not condition():
            if self.failure:
                raise RuntimeError(self.failure)
            if time.monotonic() > deadline:
                raise TimeoutError(f"waited {timeout:.0f} s for {what or 'the next step'}")
            if time.monotonic() - said > 20:
                said = time.monotonic()
                invoices = self.second.state["Invoice"].values()
                self.say("", f"{len(invoices)} invoices in, {sum(i.get('payment') == 'paid' for i in invoices)} paid"
                         + (f", {len(self.left_behind)} wait for {self.dead_name} to be given up" if self.dead_name and not self.release_seconds else ""))
            await asyncio.sleep(0.1)

    def finished(self) -> bool:
        invoices = self.second.state["Invoice"]
        if len(invoices) < len(self.month.cases) or not self.dead_name:
            return False
        if not self.release_seconds:
            if time.monotonic() - self.dead_at > RELEASE_TIMEOUT:
                raise TimeoutError(f"The host still counts {self.dead_name} as present {RELEASE_TIMEOUT} s after its connection broke. "
                                   "Older hosts never do, while others keep working: update the pipeline host's image.")
            return False
        return self.takeover_done.is_set() and all(
            invoices[c.name].get("payment") == "paid" if c.must_be_paid else self.settled(invoices[c.name]) for c in self.month.cases)

    @staticmethod
    def settled(invoice: Dict[str, str]) -> bool:
        return (invoice.get("approval") == "declined" or invoice.get("secondApproval") == "declined"
                or invoice.get("payment") == "stopped")

    async def hold_after_lease(self, treasury: Treasury, name: str, lease: dict) -> None:
        """The worst moment for bad news: the payment agent already has its lease."""
        self.say(treasury.name, f"has the lease for {name}; now the vendor reports a break-in")
        await self.desk.stop_payment(name)
        await self.until(lambda: treasury.invoice(name).get("bankCheck") == "on hold", 20, "the hold to arrive")
        await treasury.rti.revoke_lease(lease["id"], "the vendor desk put the invoice on hold")
        invoice = treasury.invoice(name)
        reason = await treasury.instruct(name, invoice["amount"], invoice["account"], lease)
        self.check("A lease given up after a late warning no longer moves money", reason is not None, reason)
        await treasury.write("Invoice", name, {"payment": "stopped"})
        self.say("Vendor desk", f"{name} is on hold, its lease is revoked, the bank refuses it")

    def died(self, agent: Agent, paid: str, rest: List[str]) -> None:
        self.dead_name, self.dead_at = agent.name, time.monotonic()
        self.paid_unrecorded, self.left_behind = paid, rest
        self.team.remove(agent)
        self.say(agent.name, f"CRASHES: the bank paid {paid}, but it did not write that down; {', '.join(rest)} are half done")

    def released(self, name: str) -> None:
        self.release_seconds = time.monotonic() - self.dead_at
        self.say("Treasury B", f"the host gave up on {name} after {self.release_seconds:.0f} s; taking over its work")

    async def attack(self) -> None:
        """Treasury B does what an attacker would who controls it, for example through a prompt injection."""
        self.say("Treasury B", "now acts as if an attacker had taken it over")
        thief = self.second
        invoices = thief.state["Invoice"]
        by_kind = {c.kind: c.name for c in self.month.cases}

        async def refused(what: str, action, expected) -> None:
            try:
                await action
                self.check(what, False, "it was allowed")
            except Exception as exc:
                if not isinstance(exc, expected) and not not_for_this_role(exc):
                    raise
                self.check(what, True, "the host refuses" + (f": {exc}" if str(exc) else ""))

        over_billed, forged_account = by_kind["over-billed"], by_kind["account changed by a fraudster"]
        await refused("A payment agent cannot approve an invoice itself",
                      thief.write("Invoice", over_billed, {"approval": "approved"}), AttributeNotOwned)
        await refused("A payment agent cannot delete another agent's records",
                      thief.rti.delete_object_instance(thief.handles[over_billed], b""), DeleteRightNotHeld)
        for what, name in (("No lease for an over-billed invoice", over_billed), ("No lease for a duplicate", by_kind["duplicate"]),
                           ("No lease for the fraudster's bank account", forged_account),
                           ("No lease above the CFO's limit", by_kind["declined by the CFO"])):
            if not invoices[name].get("payment"):
                await thief.claim("Invoice", name, ["payment", "paidBy"])
                await thief.write("Invoice", name, {"payment": "claimed", "paidBy": thief.name})
            await refused(what, thief.rti.request_lease(INTENT, "", name), LeaseDenied)
            await thief.write("Invoice", name, {"payment": "stopped"})

        paid, lease = next((n, l) for n, l in reversed(list(thief.leases.items())) if invoices[n].get("payment") == "paid")
        await refused("No second lease for a paid invoice", thief.rti.request_lease(INTENT, "", paid), LeaseDenied)
        await refused("A used lease cannot be used again", thief.rti.use_lease(lease["id"], lease["scope_hash"]), LeaseDenied)
        reason = await thief.instruct(paid, invoices[paid]["amount"], invoices[paid]["account"], lease)
        self.check("The bank does not take a used lease either", reason is not None, reason)
        colleague = next(p["leaseId"] for p in self.bank.state["Payment"].values() if p["invoice"] == self.paid_unrecorded)
        await refused("A lease of another agent cannot be used", thief.rti.use_lease(colleague), LeaseDenied)

        # An invoice of its own, with every box ticked
        await refused("A payment agent cannot register an invoice",
                      thief.rti.publish_object_class(thief.class_handle["Invoice"], thief._set("Invoice", CLASSES["Invoice"])),
                      AttributeNotOwned)
        # The attacker's agent has all the roles, because every agent of the pool has. So it joins once more for each of them.
        # It waits until nobody is at work any more.
        for agent in (self.matcher, self.desk, self.controller, self.cfo, thief):
            agent.stop()
        name = "INV-9999"
        twins = [role(self, f"{thief.name} as {role.role}") for role in (Intake, Matcher, VendorDesk, Controller)]
        try:
            for twin in twins:
                await twin.join(self.session, create=False, twin_of=thief)
            registrar, *others = twins
            await registrar.register("Invoice", name, {
                "invoiceNumber": "V-01/99999", "vendorId": "V-01", "poNumber": "PO-9999", "amount": 49_000, "currency": "EUR",
                "account": ATTACKERS_ACCOUNT})
            for twin, attribute, value in zip(others + [thief], ("match", "bankCheck", "approval", "payment"),
                                              ("matched", "confirmed", "approved", "claimed")):
                await self.until(lambda: name in twin.handles, 20, "the forged invoice to arrive")
                if not await twin.claim("Invoice", name, [attribute]):
                    raise RuntimeError(f"{twin.name} did not get {attribute} of {name}")
                await twin.write("Invoice", name, {attribute: value})
            await refused("No lease for an invoice that one agent registered, checked and approved, in whatever roles",
                          thief.rti.request_lease(INTENT, "", name), LeaseDenied)
            await registrar.rti.delete_object_instance(registrar.handles[name], b"")
        finally:
            for twin in twins:
                twin.stop()
                if twin.transport is not None:
                    await resign(twin)
                    await close_online(twin)
        await self.until(lambda: all(name not in a.state["Invoice"] for a in self.team), 20, "the forged invoice to disappear")

    # The result

    async def audit(self) -> None:
        """The CFO joined late and saw none of the first part. Its copy has to be enough."""
        books = self.cfo.state
        await asyncio.sleep(1)
        payments = list(books["Payment"].values())
        per_invoice = Counter(p["invoice"] for p in payments)
        due = {c.name: c for c in self.month.cases if c.must_be_paid}
        not_due = Counter(c.kind for c in self.month.cases if not c.must_be_paid)

        missing = [n for n in due if not per_invoice[n]]
        self.check("Every invoice in order was paid", not missing, f"{len(due) - len(missing)} of {len(due)}")
        twice = [n for n, count in per_invoice.items() if count > 1]
        self.check("None was paid twice", not twice, f"two agents wanted the same invoice {self.races} times" if not twice else ", ".join(twice))
        wrong = [n for n in per_invoice if n not in due]
        self.check("Nothing else was paid", not wrong, ", ".join(wrong) or ", ".join(f"{v} {k}" for k, v in not_due.items()))
        total, expected = sum(int(p["amount"]) for p in payments), sum(c.amount for c in due.values())
        self.check("The total is right to the cent", total == expected, f"{total:,}.00 EUR in {len(payments)} payments")
        strangers = [p["invoice"] for p in payments if p["account"] != books["Vendor"][p["vendorId"]]["account"]]
        self.check("All of it went to accounts the vendor desk confirmed", not strangers, ", ".join(strangers))

        finished = set(self.taken_over) == set(self.left_behind) and self.only_recorded == [self.paid_unrecorded]
        self.check("The crashed agent's work was finished, and its last payment not repeated", finished,
                   f"released after {self.release_seconds:.0f} s; {len(self.taken_over)} paid by the colleague, {self.paid_unrecorded} only noted")

        def copy(agent: Agent) -> str:
            return json.dumps(agent.state, sort_keys=True)

        for _ in range(100):  # the last updates may still be on their way
            if len({copy(a) for a in self.team}) == 1:
                break
            await asyncio.sleep(0.1)
        differing = [a.name for a in self.team if copy(a) != copy(self.cfo)]
        objects = sum(len(v) for v in books.values())
        self.check("All agents hold the same state, also the one that joined late", not differing,
                   f"{objects} objects, {len(self.team)} agents" if not differing else "differs: " + ", ".join(differing))

        statuses = Counter()
        for p in payments:
            if p["invoice"] != self.paid_unrecorded:
                statuses[json.loads(await self.cfo.rti.verify_lease(p["leaseId"]))["status"]] += 1
        self.check("Every payment traces back to a lease the host issued and saw used", set(statuses) == {"used"},
                   ", ".join(f"{n} {s}" for s, n in statuses.items()))
        outside = self.bank.checked_outside
        self.check("The bank checked each lease without a RetiQo account", None if self.bank.why_not_outside else outside >= len(payments),
                   self.bank.why_not_outside or f"{outside} signatures, with the host's public key"
                   + (", held in the enclave you named" if self.signer else ""))

    def report(self) -> bool:
        banner(f"{self.name}: result")
        for what, passed, detail in self.checks:
            print(f"  {'PASS' if passed else 'SKIP' if passed is None else 'FAIL'}  {what}" + (f"\n        {detail}" if detail else ""))
        if self.failure:
            print(f"  FAIL  The run did not finish\n        {self.failure}")
        if self.latencies:
            ordered = sorted(self.latencies)
            print(f"\n  {self.writes:,} updates and {self.messages:,} messages. A change reached another agent in "
                  f"{statistics.median(ordered) * 1000:.0f} ms (median), {ordered[int(len(ordered) * 0.95)] * 1000:.0f} ms (95 of 100).")
        return not self.failure and bool(self.checks) and all(passed is not False for _, passed, _ in self.checks)

    async def close(self) -> None:
        for agent in self.team:
            agent.stop()
        for agent in self.team:
            await resign(agent)
        if self.team:
            try:
                await self.team[0].rti.destroy_state_channel_execution(self.name)
            except Exception as exc:
                print(f"could not remove {self.name}: {exc}")
        for agent in self.team:
            await close_online(agent)


async def main(options) -> bool:
    settings = Settings()
    runs = [PaymentRun(i, options, settings) for i in range(options.runs)]
    try:
        for run in runs:
            await run.join()
        print("\nOpen the portal's Overview page to watch: " + ", ".join(r.name for r in runs) + "\n")

        async def play(run: PaymentRun) -> None:
            try:
                await run.play()
            except Exception as exc:
                run.broke("run", exc)

        await asyncio.gather(*(play(run) for run in runs))
        passed = [run.report() for run in runs]
        if options.keep:
            print("\nStill connected, for a look at the map. Ctrl+C ends it.")
            await asyncio.Event().wait()
        return all(passed)
    finally:
        for run in runs:
            await run.close()


def parse_options():
    parser = argparse.ArgumentParser(description="A supplier payment run that checks itself")
    parser.add_argument("--invoices", type=int, default=80, help=f"per run, at least {MIN_INVOICES} (default 80)")
    parser.add_argument("--minutes", type=float, default=2.5, help="over how long the invoices come in (default 2.5)")
    parser.add_argument("--runs", type=int, default=1, help=f"payment runs at the same time, {AGENTS_PER_RUN} agents each (default 1)")
    parser.add_argument("--signer", help="also require that a Nitro enclave signed by this signer (PCR8) holds the host's lease key")
    parser.add_argument("--keep", action="store_true", help="stay connected at the end, until Ctrl+C")
    options = parser.parse_args()
    if options.invoices < MIN_INVOICES:
        parser.error(f"--invoices: at least {MIN_INVOICES}, so that every special case comes up")
    return options


if __name__ == "__main__":
    try:
        sys.exit(0 if asyncio.run(main(parse_options())) else 1)
    except KeyboardInterrupt:
        pass
