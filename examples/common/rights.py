# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
What a role may do by the contract in schema.scd.

An agent says to the host what it is going to write and send before it does, and the host refuses what its role may not.
So it has to know. Whatever a contract does not restrict is open to every role.
"""
import json
from typing import Dict, List, Optional


class Rights:
    def __init__(self, scd_text: str, role: Optional[str]) -> None:
        scd = json.loads(scd_text)
        self.role = role
        self.roles: List[str] = scd.get("roles", [])
        self._classes: Dict[str, dict] = {}
        self._messages: Dict[str, dict] = {}
        self._collect(scd.get("entities", []), "entities", self._classes)
        self._collect(scd.get("interactions", []), "interactions", self._messages)

    def _collect(self, items: List[dict], children: str, found: Dict[str, dict]) -> None:
        for item in items:
            found[item["name"]] = item
            self._collect(item.get(children, []), children, found)

    def _allowed(self, item: dict, what: str) -> bool:
        return what not in item or self.role in item[what]

    def creates(self, class_name: str) -> bool:
        return self._allowed(self._classes[class_name], "create")

    def writes(self, class_name: str) -> List[str]:
        """The attributes of the class that the role may write."""
        return [a["name"] for a in self._classes[class_name]["attributes"] if self._allowed(a, "write")]

    def sends(self, message: str) -> bool:
        return self._allowed(self._messages[message], "send")

    def hears(self, message: str) -> bool:
        return self._allowed(self._messages[message], "receive")
