# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
From a decision to an action: sign-off sheets, leases, and the agent that carries things out.

An approval that only the agents know about stops nobody. Here the host enforces it:

1. For each version of a decision, the proposer lays out a sign-off sheet (SignOff), with one
   field for each reviewer. The name of the sheet contains a hash of the exact terms.
2. Each reviewer that approves takes its own field and signs. By the contract only its role may
   write it, and the host gives a field to one agent, so nobody else can change it.
3. The proposer asks for a lease for that sheet. The rule in schema.scd lets the host issue one
   only if every reviewer has signed, all of them and the proposer are different agents, and it has
   not been carried out yet.
4. The proposer sends the order with the lease to the executor: a bank, an ERP system, a broker.
   The executor moves only after its own checks, see Executor.objection.

So the host makes sure that somebody with each role has signed. Which agents those are supposed to be
is for the executor to know, so it also asks the host who owns the signatures.
"""
import asyncio
import functools
import hashlib
import json
import os
import re
from typing import Dict, List, Optional, Tuple

from retiqo import LeaseDenied
from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory
from retiqo.rti.supplied_parameters import SuppliedParametersFactory

from .ledger import ACTION_INTERACTIONS
from .memory import attribute_handles, parameter_handles
from .runtime import Agent, issuer_of

SIGNED = "APPROVE"
SHEET_FIELDS = ["decisionId", "version", "terms"]
CARRIED_OUT = "carriedOut"
ANSWER_TIMEOUT = 60


def field_of(role: str) -> str:
    """The sheet's field for a reviewer: vendor-compliance signs in vendorCompliance."""
    return re.sub(r"-(\w)", lambda m: m.group(1).upper(), role)


def fingerprint(terms: str) -> str:
    return hashlib.sha256(terms.encode()).hexdigest()[:16]


def sheet_name(decision_id: str, version: int, terms: str) -> str:
    return f"{decision_id}/v{version}/{fingerprint(terms)}"


class Desk:
    """One agent's access to the sign-off sheets and the orders."""

    def __init__(self, agent: Agent, roles: List[str]) -> None:
        self.agent = agent
        self.rti = agent.rti
        self.roles = roles
        self.sheets: Dict[str, int] = {}  # name -> object handle
        self.results: Dict[str, dict] = {}  # lease ID -> what the executor answered
        self.orders: asyncio.Queue = asyncio.Queue()
        self._mine: Dict[int, Dict[str, str]] = {}  # what this agent wrote on which sheet
        self._claims: Dict[int, asyncio.Future] = {}
        self._owners: Dict[Tuple[int, int], asyncio.Future] = {}
        agent.actor.listeners.append(self)

    async def open(self, writes: List[str], hears: str) -> "Desk":
        """writes: the fields of a sheet that this agent fills in. hears: ActionOrder, ActionResult or nothing."""
        self.sheet_class = await self.rti.get_object_class_handle("ObjectRoot.SignOff")
        names = SHEET_FIELDS + [field_of(r) for r in self.roles] + [CARRIED_OUT]
        self.fields = await attribute_handles(self.rti, self.sheet_class, names)
        self.interactions, self.parameters = {}, {}
        for name, parameters in ACTION_INTERACTIONS.items():
            handle = self.interactions[name] = await self.rti.get_interaction_class_handle(f"InteractionRoot.{name}")
            self.parameters[name] = await parameter_handles(self.rti, handle, parameters)
        await self.rti.publish_object_class(
            self.sheet_class, AttributeHandleSetFactory.create([self.fields[f] for f in writes]))
        await self.rti.subscribe_object_class_attributes(
            self.sheet_class, AttributeHandleSetFactory.create(list(self.fields.values())))
        for name, handle in self.interactions.items():
            if name == hears:
                await self.rti.subscribe_interaction_class(handle)
            elif self.agent.rights.sends(name):
                await self.rti.publish_interaction_class(handle)
        return self

    # ----- signing ------------------------------------------------------------

    async def lay_out(self, decision_id: str, version: int, terms: str) -> str:
        """The proposer's part: a sheet for this version, for the reviewers to sign."""
        name = sheet_name(decision_id, version, terms)
        self.sheets[name] = await self.rti.register_object_instance(self.sheet_class, name)
        await self._write(self.sheets[name], {"decisionId": decision_id, "version": str(version), "terms": terms})
        return name

    async def sign(self, role: str, decision_id: str, version: int, terms: str) -> None:
        """The reviewer's part. It works out the name from the terms it has reviewed, so it cannot be
        given a sheet for anything else."""
        name = sheet_name(decision_id, version, terms)
        await self._until(lambda: name in self.sheets, f"the sign-off sheet {name}")
        if not await self.take(self.sheets[name], field_of(role)):
            raise RuntimeError(f"someone else has the {role} field of {name}")
        await self._write(self.sheets[name], {field_of(role): SIGNED})

    async def take(self, sheet: int, field: str) -> bool:
        """Become the owner of a field. False if another agent has it."""
        answer = self._claims[sheet] = asyncio.get_running_loop().create_future()
        try:
            await self.rti.attribute_ownership_acquisition_if_available(
                sheet, AttributeHandleSetFactory.create([self.fields[field]]))
            return await asyncio.wait_for(answer, ANSWER_TIMEOUT)
        finally:
            self._claims.pop(sheet, None)

    async def owner(self, sheet: int, field: str) -> Optional[str]:
        """The device ID of the agent that owns a field, as the host knows it."""
        key = (sheet, self.fields[field])
        answer = self._owners[key] = asyncio.get_running_loop().create_future()
        try:
            await self.rti.query_attribute_ownership(*key)
            handle = await asyncio.wait_for(answer, ANSWER_TIMEOUT)
        finally:
            self._owners.pop(key, None)
        return None if handle is None else json.loads(await self.rti.get_actor(handle))["device_id"]

    async def _write(self, sheet: int, values: Dict[str, str]) -> None:
        self._mine.setdefault(sheet, {}).update(values)
        supplied = SuppliedAttributesFactory.create()
        for name, value in values.items():
            supplied.add(self.fields[name], value.encode())
        await self.rti.update_attribute_values(sheet, supplied, b"signoff")

    # ----- acting -------------------------------------------------------------

    async def lease(self, action: str, sheet: str) -> dict:
        """Ask the host for permission. Raises LeaseDenied if the rule in schema.scd does not hold."""
        return json.loads(await self.rti.request_lease(action, "", sheet))

    async def order(self, decision_id: str, sheet: str, terms: str, lease: dict) -> dict:
        """Tell the executor to act, and wait for its answer: {done, detail}. Raises if it had an error."""
        self.results.pop(lease["id"], None)
        await self._send("ActionOrder", decisionId=decision_id, signOff=sheet, terms=terms,
                         leaseId=lease["id"], leaseToken=lease.get("token") or "")
        await self._until(lambda: lease["id"] in self.results, f"an answer about {decision_id}")
        answer = self.results.pop(lease["id"])
        if answer["error"]:
            raise RuntimeError(f"the executor had an error: {answer['detail']}")
        return answer

    async def _send(self, interaction: str, **values: str) -> None:
        supplied = SuppliedParametersFactory.create()
        for name, value in values.items():
            supplied.add(self.parameters[interaction][name], value.encode())
        await self.rti.send_interaction(self.interactions[interaction], supplied, interaction.encode())

    async def _until(self, condition, what: str) -> None:
        deadline = asyncio.get_running_loop().time() + ANSWER_TIMEOUT
        while not condition():
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError(f"[{self.agent.name}] {what} did not arrive within {ANSWER_TIMEOUT} s")
            await asyncio.sleep(0.02)

    # ----- callbacks, forwarded by MemoryActor ----------------------------------

    def on_discover(self, the_object: int, the_object_class: int, object_name: str) -> None:
        if the_object_class == getattr(self, "sheet_class", None):
            self.sheets[object_name] = the_object

    def on_reflect(self, the_object: int, the_attributes) -> None:
        pass  # what counts is what the host says when it issues the lease

    async def on_provide(self, the_object: int) -> None:
        if the_object in self._mine:
            await self._write(the_object, dict(self._mine[the_object]))

    def on_answer(self, the_object: int, got_it: bool) -> None:
        claim = self._claims.get(the_object)
        if claim and not claim.done():
            claim.set_result(got_it)

    def on_owner(self, the_object: int, the_attribute: int, the_owner: Optional[int]) -> None:
        question = self._owners.get((the_object, the_attribute))
        if question and not question.done():
            question.set_result(the_owner)

    def on_interaction(self, interaction_class: int, the_interaction) -> None:
        for name, handle in getattr(self, "interactions", {}).items():
            if handle == interaction_class:
                names = {h: p for p, h in self.parameters[name].items()}
                message = {names[h]: bytes(v).decode() for h, v in the_interaction if h in names}
                if name == "ActionOrder":
                    self.orders.put_nowait(message)
                else:
                    self.results[message["leaseId"]] = {
                        "done": message["done"] == "yes", "error": message["done"] == "error", "detail": message["detail"]}


class _NotPossible(Exception):
    """The lease cannot be checked from outside."""


class Executor:
    """Stands for the system that acts: it does what was approved, and only that.

    signers says which agent has to have signed for each role. In production this is part of the
    system's configuration, like the issuer: it must not come from the agents that give the orders."""

    def __init__(self, desk: Desk, action: str, signers: Dict[str, str], carry_out, host_url: str) -> None:
        self.desk = desk
        self.action = action
        self.signers = signers
        self.carry_out = carry_out  # (decision ID, terms, lease ID) -> name of the record it wrote
        self.issuer = os.getenv("RETIQO_ISSUER") or issuer_of(host_url)
        self.done: Dict[str, str] = {}  # decision ID -> lease ID
        self.checked_outside = 0  # of those it carried out
        self.why_not_outside = "the host issues leases without a token (offline, no enclave, or it could not record them)"
        self.failure: Optional[Exception] = None
        self._task = asyncio.ensure_future(self._work())

    async def _work(self) -> None:
        while True:
            order = await self.desk.orders.get()
            try:
                reason = await self.objection(order)
                if reason is None:
                    self.done[order["decisionId"]] = order["leaseId"]
                    self.checked_outside += self._checked_outside
                    sheet = self.desk.sheets[order["signOff"]]
                    # From here on the host issues no further lease for this sheet
                    if not await self.desk.take(sheet, CARRIED_OUT):
                        raise RuntimeError(f"someone else has the {CARRIED_OUT} field of {order['signOff']}")
                    await self.desk._write(sheet, {CARRIED_OUT: "yes"})
                    detail = await self.carry_out(order["decisionId"], json.loads(order["terms"]), order["leaseId"])
                else:
                    detail = reason
                done = "yes" if reason is None else "no"
            except Exception as exc:  # not an answer: it must not pass for a refusal
                self.failure = self.failure or exc
                done, detail = "error", f"{type(exc).__name__}: {exc}"
            await self.desk._send("ActionResult", decisionId=order["decisionId"], leaseId=order["leaseId"],
                                  done=done, detail=detail)

    async def objection(self, order: Dict[str, str]) -> Optional[str]:
        """Why not to do it, or None."""
        problem = await self._lease_problem(order)
        if problem:
            return problem
        name, decision_id = order["signOff"], order["decisionId"]
        if decision_id in self.done:
            return f"{decision_id} was carried out already"
        if not name.startswith(decision_id + "/") or not name.endswith("/" + fingerprint(order["terms"])):
            return "these are not the terms that were approved"
        for role, device_id in self.signers.items():
            if await self.desk.owner(self.desk.sheets[name], field_of(role)) != device_id:
                return f"the {role} signature is not from the {role} reviewer"
        return None

    async def _lease_problem(self, order: Dict[str, str]) -> Optional[str]:
        """What is wrong with the lease, or None."""
        self._checked_outside = False
        if order["leaseToken"]:
            try:
                return await self._lease_problem_outside(order)
            except _NotPossible as exc:
                self.why_not_outside = str(exc)
        # Without a token, ask the host as a member of the execution
        lease = json.loads(await self.desk.rti.verify_lease(order["leaseId"]))
        if lease["status"] != "valid":
            return f"the host says the lease is {lease['status']}"
        wanted = hashlib.sha256(f"{self.action}|{lease['execution_id']}|{order['signOff']}".encode()).hexdigest()
        if lease["scope_hash"] != wanted:
            return "the lease is for something else"
        return None

    async def _lease_problem_outside(self, order: Dict[str, str]) -> Optional[str]:
        """As someone outside RetiQo: with the token and the host's public keys alone."""
        try:
            from retiqo.verify import IssuerUnavailable, LeaseRejected, verify_lease
        except ImportError as exc:
            raise _NotPossible(f"{exc}. Install it with: pip install \"retiqo[verify]\"")
        check = functools.partial(verify_lease, order["leaseToken"], issuer=self.issuer, intent=self.action,
                                  scope=order["signOff"], live=True)
        try:
            lease = await asyncio.get_running_loop().run_in_executor(None, check)
        except IssuerUnavailable as exc:
            raise _NotPossible(str(exc))
        except LeaseRejected as exc:
            return str(exc)
        except RuntimeError as exc:  # the cryptography package is missing or too old
            raise _NotPossible(f"{exc}. Install it with: pip install \"retiqo[verify]\"")
        self._checked_outside = True
        return None if lease.id == order["leaseId"] else "the token belongs to another lease"

    def stop(self) -> None:
        self._task.cancel()


__all__ = ["CARRIED_OUT", "Desk", "Executor", "LeaseDenied", "field_of", "fingerprint", "sheet_name"]
