# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Domain records (purchase orders, shipments, payments...) next to the decision record.

Each domain record carries the decisionId that authorized it and the leaseId it was carried out
with, so anyone reading the operational state can trace it back to who decided, who reviewed and why.
"""
from typing import Dict, List

from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory

from .memory import attribute_handles
from .runtime import Agent


class DomainRecords:
    """One agent's access to one class of domain records."""

    def __init__(self, agent: Agent, class_name: str, attributes: List[str]) -> None:
        self.rti = agent.rti
        self.class_name = class_name
        self.names = attributes
        self.records: Dict[str, Dict[str, str]] = {}  # by object name, as far as this agent can see
        self._objects: Dict[int, str] = {}
        self._mine: Dict[int, str] = {}
        agent.actor.listeners.append(self)

    async def open(self, write: bool) -> "DomainRecords":
        """Write the records, or read them."""
        self._class = await self.rti.get_object_class_handle(f"ObjectRoot.{self.class_name}")
        self._attributes = await attribute_handles(self.rti, self._class, self.names)
        everything = AttributeHandleSetFactory.create(list(self._attributes.values()))
        if write:
            await self.rti.publish_object_class(self._class, everything)
        else:
            await self.rti.subscribe_object_class_attributes(self._class, everything)
            await self.rti.request_class_attribute_value_update(self._class, everything)
        return self

    async def write(self, object_name: str, values: Dict[str, str]) -> None:
        handle = await self.rti.register_object_instance(self._class, object_name)
        self._mine[handle] = object_name
        self.records[object_name] = {k: str(v) for k, v in values.items()}
        await self._send(handle)

    async def _send(self, handle: int) -> None:
        supplied = SuppliedAttributesFactory.create()
        for name, value in self.records[self._mine[handle]].items():
            supplied.add(self._attributes[name], value.encode("utf-8"))
        await self.rti.update_attribute_values(handle, supplied, self.class_name.encode())

    # Callbacks, forwarded by MemoryActor

    def on_discover(self, the_object: int, the_object_class: int, object_name: str) -> None:
        if the_object_class == getattr(self, "_class", None):
            self._objects[the_object] = object_name
            self.records.setdefault(object_name, {})

    def on_reflect(self, the_object: int, the_attributes) -> None:
        if the_object in self._objects:
            names = {handle: name for name, handle in self._attributes.items()}
            self.records[self._objects[the_object]].update(
                {names[h]: bytes(v).decode() for h, v in the_attributes if h in names})

    async def on_provide(self, the_object: int) -> None:
        if the_object in self._mine:
            await self._send(the_object)

    def on_answer(self, the_object: int, got_it: bool) -> None: pass
    def on_owner(self, the_object: int, the_attribute: int, the_owner) -> None: pass
    def on_interaction(self, interaction_class: int, the_interaction) -> None: pass
