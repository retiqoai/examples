# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
An in-process stand-in for a RetiQo instance host, used by `--offline` runs and the tests.

It implements the subset of the RTISurrogate API the examples use: handle lookups,
publish/subscribe, object registration, attribute updates with ownership checks, taking over
attributes, interactions, value-update requests, the actor directory, the roles in schema.scd, and
leases by its rules. It is a teaching and testing aid, not a replacement for RetiQo: there is no
persistence, signing, consensus or network, and its leases carry no token.
"""
import hashlib
import json
import uuid
from typing import Dict, List, Optional, Set

from retiqo import LeaseDenied, RTIInternalError
from retiqo.exceptions import AttributeNotOwned, DeleteRightNotHeld, ObjectNotKnown
from retiqo.rti.reflected_attributes import ReflectedAttributes
from retiqo.rti.received_interaction import ReceivedInteraction

from .rights import Rights

RIGHT_TO_DELETE = 1


class LocalObject:
    def __init__(self, handle: int, the_class: int, name: str, author: "LocalRTI") -> None:
        self.handle, self.the_class, self.name, self.author = handle, the_class, name, author
        self.values: Dict[int, bytes] = {}
        self.writers: Dict[int, str] = {}  # which agent wrote the value, by attribute
        self.owners: Dict[int, "LocalRTI"] = {}  # by attribute
        self.heirs: Dict[int, "LocalRTI"] = {}  # who gets an attribute when its owner leaves


class LocalExecution:
    """One state channel execution shared by every LocalRTI that joins it."""

    def __init__(self, name: str, scd_text: str) -> None:
        self.name = name
        self._next = RIGHT_TO_DELETE + 1
        self.class_handles: Dict[str, int] = {}
        self.class_attributes: Dict[int, Dict[str, int]] = {}
        self.interaction_handles: Dict[str, int] = {}
        self.interaction_parameters: Dict[int, Dict[str, int]] = {}
        scd = json.loads(scd_text)
        self._load(scd)
        self.scd_text = scd_text
        self.predicates = {p["name"]: p["definition"] for p in scd.get("predicates", [])}
        self.lease_rules = {r["intent"]: r for r in scd.get("lease_rules", [])}
        self.members: List["LocalRTI"] = []
        self.objects: Dict[int, LocalObject] = {}
        self.leases: Dict[str, dict] = {}
        self.companies: Dict[str, str] = {}  # of every agent that was ever in it

    def _handle(self) -> int:
        handle = self._next
        self._next += 1
        return handle

    def _load(self, scd: dict) -> None:
        def walk_entities(entities, prefix, inherited):
            for entity in entities:
                full = f"{prefix}.{entity['name']}" if prefix else entity["name"]
                names = inherited + [a["name"] for a in entity.get("attributes", [])]
                handle = self._handle()
                self.class_handles[full] = handle
                self.class_attributes[handle] = {n: self._handle() for n in names if n != "rightToDelete"}
                walk_entities(entity.get("entities", []), full, names)

        def walk_interactions(interactions, prefix, inherited):
            for interaction in interactions:
                full = f"{prefix}.{interaction['name']}" if prefix else interaction["name"]
                names = inherited + list(interaction.get("parameters", []))
                handle = self._handle()
                self.interaction_handles[full] = handle
                self.interaction_parameters[handle] = {n: self._handle() for n in names}
                walk_interactions(interaction.get("interactions", []), full, names)

        walk_entities(scd.get("entities", []), "", [])
        walk_interactions(scd.get("interactions", []), "", [])

    def find(self, handle: int) -> LocalObject:
        if handle not in self.objects:
            raise ObjectNotKnown(f"object {handle}")
        return self.objects[handle]

    def class_name(self, handle: int) -> str:
        return next(n for n, h in self.class_handles.items() if h == handle).split(".")[-1]

    def interaction_name(self, handle: int) -> str:
        return next(n for n, h in self.interaction_handles.items() if h == handle).split(".")[-1]

    def holds(self, expression: dict, scope: str) -> bool:
        """Evaluate a predicate of schema.scd for the object that the scope names."""
        if "all" in expression:
            return all(self.holds(e, scope) for e in expression["all"])
        if "any" in expression:
            return any(self.holds(e, scope) for e in expression["any"])
        if "not" in expression:
            return not self.holds(expression["not"], scope)
        if "different_agents" in expression:
            writers = [self._value(*name.split("."), scope)[1] for name in expression["different_agents"]]
            return None not in writers and len(set(writers)) == len(writers)
        if "different_companies" in expression:
            writers = [self._value(*name.split("."), scope)[1] for name in expression["different_companies"]]
            return None not in writers and len({self.companies[w] for w in writers}) == len(writers)
        value, _ = self._value(expression["entity"], expression["attribute"], scope)
        if value is None:
            return False
        if "gte" in expression:
            try:
                return float(value.decode()) >= expression["gte"]
            except ValueError:
                return False
        return value.decode() == expression["equals"]

    def _value(self, entity: str, attribute: str, scope: str):
        """What an attribute of the object says, and which agent wrote that."""
        the_class = self.class_handles[f"ObjectRoot.{entity}"]
        named = next((o for o in self.objects.values() if o.the_class == the_class and o.name == scope), None)
        handle = self.class_attributes[the_class][attribute]
        # Like the host: only what somebody still stands behind counts
        return (named.values.get(handle), named.writers.get(handle)) if named and named.owners.get(handle) else (None, None)


class LocalFederation:
    """Holds executions by name, like an instance host would."""

    def __init__(self) -> None:
        self.executions: Dict[str, LocalExecution] = {}
        self._connected = 0
        self._lost: List["LocalRTI"] = []

    def connect(self, device_id: Optional[str] = None, company: str = "") -> "LocalRTI":
        """device_id: connect an agent once more. company: whose agent it is, if not that of the host's company"""
        self._connected += 1
        return LocalRTI(self, self._connected, device_id, company)

    def lose(self, rti: "LocalRTI") -> None:
        """A connection broke. A host notices that after a while; here it is dealt with at settle()."""
        self._lost.append(rti)
        rti.execution.members.remove(rti)

    async def settle(self) -> None:
        for rti in self._lost:
            await rti._let_go(delete=True)
        self._lost.clear()


class LocalRTI:
    """Per-agent connection to a LocalFederation. Mirrors RTISurrogate method names."""

    def __init__(self, federation: LocalFederation, number: int, device_id: Optional[str] = None,
                 company: str = "") -> None:
        self.federation = federation
        self.company = company
        self.handle = number
        self.device_id = device_id or f"local-agent-{number}"
        self.rights: Optional[Rights] = None
        self.execution: Optional[LocalExecution] = None
        self.actor = None
        self.published: Dict[int, Set[int]] = {}
        self.subscribed: Dict[int, Set[int]] = {}
        self.published_interactions: Set[int] = set()
        self.subscribed_interactions: Set[int] = set()

    # ----- execution lifecycle ---------------------------------------------

    async def create_state_channel_execution(self, execution_name: str, scd: str) -> None:
        if execution_name in self.federation.executions:
            raise RuntimeError(f"execution {execution_name} already exists")
        self.federation.executions[execution_name] = LocalExecution(execution_name, scd)

    async def destroy_state_channel_execution(self, execution_name: str) -> None:
        self.federation.executions.pop(execution_name, None)

    async def join_state_channel_execution(self, actor_type: str, state_channel_execution_name: str,
                                           public_key: bytes, actor_reference, role: Optional[str] = None) -> bytes:
        self.execution = self.federation.executions[state_channel_execution_name]
        self.rights = Rights(self.execution.scd_text, role)
        self.actor = actor_reference
        self.execution.members.append(self)
        self.execution.companies[self.device_id] = self.company
        return b""

    async def resign_state_channel_execution(self, resign_action: int) -> None:
        if self.execution and self in self.execution.members:
            self.execution.members.remove(self)
            await self._let_go(delete=False)

    async def _let_go(self, delete: bool) -> None:
        """Give up everything this agent owns. Its heirs get it; what nobody wants is deleted if it is lost."""
        for obj in list(self.execution.objects.values()):
            mine = [a for a, owner in obj.owners.items() if owner is self]
            gained: Dict["LocalRTI", List[int]] = {}
            for attribute in mine:
                heir = obj.heirs.pop(attribute, None)
                if heir in self.execution.members:
                    obj.owners[attribute] = heir
                    gained.setdefault(heir, []).append(attribute)
                else:
                    del obj.owners[attribute]
            for heir, attributes in gained.items():
                await heir.actor.attribute_ownership_acquisition_notification(obj.handle, attributes)
            if delete and RIGHT_TO_DELETE in mine and RIGHT_TO_DELETE not in obj.owners:
                await self._remove(obj)

    async def _remove(self, obj: LocalObject) -> None:
        del self.execution.objects[obj.handle]
        for member in list(self.execution.members):
            if member is not self and obj.the_class in member.subscribed:
                await member.actor.remove_object_instance(obj.handle, b"")

    # ----- the actor directory ----------------------------------------------

    async def get_self(self) -> str:
        return json.dumps({"handle": str(self.handle), "device_id": self.device_id})

    async def get_actor(self, the_actor: int) -> str:
        return await next(m for m in self.execution.members if m.handle == the_actor).get_self()

    async def get_object_info(self, the_object: int) -> str:
        return json.dumps({"author": self.execution.find(the_object).author.device_id})

    # ----- handle lookups ----------------------------------------------------

    async def get_object_class_handle(self, name: str) -> int:
        return self.execution.class_handles[name]

    async def get_attribute_handle(self, name: str, the_class: int) -> int:
        return self.execution.class_attributes[the_class][name]

    async def get_interaction_class_handle(self, name: str) -> int:
        return self.execution.interaction_handles[name]

    async def get_parameter_handle(self, name: str, the_interaction: int) -> int:
        return self.execution.interaction_parameters[the_interaction][name]

    # ----- what the contract allows the agent's role --------------------------

    def _require(self, allowed: bool, what: str) -> None:
        if not allowed:
            raise RTIInternalError(f"the role {self.rights.role} may not {what}: the contract allows others")

    def _require_write(self, the_class: int, attributes) -> None:
        name = self.execution.class_name(the_class)
        names = {h: n for n, h in self.execution.class_attributes[the_class].items()}
        for handle in attributes:
            if handle != RIGHT_TO_DELETE:
                self._require(names[handle] in self.rights.writes(name), f"write {name}.{names[handle]}")

    # ----- declarations ------------------------------------------------------

    async def publish_object_class(self, the_class: int, attribute_list) -> None:
        self._require_write(the_class, attribute_list)
        self.published[the_class] = set(attribute_list)

    async def subscribe_object_class_attributes(self, the_class: int, attribute_list) -> None:
        self.subscribed[the_class] = set(attribute_list)
        for obj in list(self.execution.objects.values()):
            if obj.the_class == the_class and obj.author is not self:
                await self.actor.discover_object_instance(obj.handle, the_class, obj.name)

    async def publish_interaction_class(self, the_interaction: int) -> None:
        name = self.execution.interaction_name(the_interaction)
        self._require(self.rights.sends(name), f"send {name}")
        self.published_interactions.add(the_interaction)

    async def subscribe_interaction_class(self, the_class: int) -> None:
        name = self.execution.interaction_name(the_class)
        self._require(self.rights.hears(name), f"receive {name}")
        self.subscribed_interactions.add(the_class)

    # ----- objects and interactions -----------------------------------------

    async def register_object_instance(self, the_class: int, the_object_name: str) -> int:
        if the_class not in self.published:
            raise RuntimeError("ObjectClassNotPublished")
        execution = self.execution
        name = execution.class_name(the_class)
        self._require(self.rights.creates(name), f"create {name}")
        if any(o.name == the_object_name for o in execution.objects.values()):
            raise RuntimeError(f"ObjectAlreadyRegistered: {the_object_name}")
        obj = LocalObject(execution._handle(), the_class, the_object_name, self)
        obj.owners = {a: self for a in self.published[the_class] | {RIGHT_TO_DELETE}}
        execution.objects[obj.handle] = obj
        for member in list(execution.members):
            if member is not self and the_class in member.subscribed:
                await member.actor.discover_object_instance(obj.handle, the_class, the_object_name)
        return obj.handle

    async def update_attribute_values(self, the_object: int, the_attributes, user_supplied_tag: bytes) -> None:
        obj = self.execution.find(the_object)
        self._require_write(obj.the_class, [handle for handle, _ in the_attributes])
        if any(obj.owners.get(handle) is not self for handle, _ in the_attributes):
            raise AttributeNotOwned(obj.name)
        for handle, value in the_attributes:
            obj.values[handle], obj.writers[handle] = value, self.device_id
        for member in list(self.execution.members):
            if member is self or obj.the_class not in member.subscribed:
                continue
            reflected = ReflectedAttributes()
            for handle, value in the_attributes:
                if handle in member.subscribed[obj.the_class]:
                    reflected.add(handle, value)
            if reflected.size():
                await member.actor.reflect_attribute_values(the_object, reflected, user_supplied_tag)

    async def delete_object_instance(self, the_object: int, user_supplied_tag: bytes) -> None:
        obj = self.execution.find(the_object)
        if obj.owners.get(RIGHT_TO_DELETE) is not self:
            raise DeleteRightNotHeld(f"{obj.name} belongs to another agent")
        await self._remove(obj)

    async def send_interaction(self, the_interaction: int, the_parameters, user_supplied_tag: bytes) -> None:
        if the_interaction not in self.published_interactions:
            raise RuntimeError("InteractionClassNotPublished")
        for member in list(self.execution.members):
            if member is not self and the_interaction in member.subscribed_interactions:
                received = ReceivedInteraction(the_interaction)
                for handle, value in the_parameters:
                    received.add_parameter(handle, value)
                await member.actor.receive_interaction(the_interaction, received, user_supplied_tag)

    async def request_class_attribute_value_update(self, the_class: int, attribute_list) -> None:
        for obj in list(self.execution.objects.values()):
            if obj.the_class == the_class:
                for owner in {o for o in obj.owners.values() if o is not self and o in self.execution.members}:
                    await owner.actor.provide_attribute_value_update(obj.handle, attribute_list)

    # ----- ownership ---------------------------------------------------------

    async def attribute_ownership_acquisition_if_available(self, the_object: int, desired_attributes) -> None:
        obj = self.execution.find(the_object)
        self._require_write(obj.the_class, desired_attributes)
        free = [a for a in desired_attributes if a not in obj.owners]
        taken = [a for a in desired_attributes if a in obj.owners]
        obj.owners.update({a: self for a in free})
        if free:
            await self.actor.attribute_ownership_acquisition_notification(the_object, free)
        await self.actor.attribute_ownership_unavailable(the_object, taken)

    async def attribute_ownership_acquisition(self, the_object: int, desired_attributes, user_supplied_tag: bytes) -> None:
        obj = self.execution.find(the_object)
        obj.heirs.update({a: self for a in desired_attributes if a in obj.owners})
        await self.attribute_ownership_acquisition_if_available(
            the_object, [a for a in desired_attributes if a not in obj.owners])

    async def query_attribute_ownership(self, the_object: int, the_attribute: int) -> None:
        owner = self.execution.find(the_object).owners.get(the_attribute)
        if owner is None:
            await self.actor.attribute_is_not_owned(the_object, the_attribute)
        else:
            await self.actor.inform_attribute_ownership(the_object, the_attribute, owner.handle)

    # ----- leases ------------------------------------------------------------

    async def request_lease(self, intent: str, consensus_id: str = "", requested_scope: str = "") -> str:
        execution = self.execution
        rule = execution.lease_rules.get(intent)
        if rule is not None and self.rights.role not in rule.get("roles", [self.rights.role]):
            raise LeaseDenied(f"the role {self.rights.role} may not get a lease to {intent}: the contract allows {', '.join(rule['roles'])}")
        if rule is None or not execution.holds(execution.predicates[rule["predicate"]], requested_scope):
            raise LeaseDenied(f"Predicate evaluation failed for: {rule['predicate'] if rule else intent}. Lease issuance denied.")
        scope_hash = hashlib.sha256(f"{intent}|{execution.name}|{requested_scope}".encode()).hexdigest()
        lease = {"id": str(uuid.uuid4()), "intent": intent, "execution_id": execution.name, "scope_hash": scope_hash,
                 "status": "valid", "holder": self.device_id}
        execution.leases[lease["id"]] = lease
        return json.dumps(lease)

    async def use_lease(self, lease_id: str, scope_hash: str = "") -> str:
        lease = self.execution.leases[lease_id]
        if lease["holder"] != self.device_id:
            raise LeaseDenied(f"lease {lease_id} was issued to another actor")
        if lease["status"] != "valid":
            raise LeaseDenied(f"lease {lease_id} was already {lease['status']}")
        lease["status"] = "used"
        return json.dumps(lease)

    async def verify_lease(self, lease_id: str) -> str:
        return json.dumps(self.execution.leases.get(lease_id, {"id": lease_id, "status": "unknown"}))
