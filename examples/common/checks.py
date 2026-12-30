# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""What an example expects of the host, and whether it held. main.py exits with 0 if nothing failed."""
import os
import traceback
from typing import Awaitable, List, Optional, Tuple

from retiqo import RTIInternalError
from retiqo.exceptions import AttributeNotOwned, DeleteRightNotHeld


def not_for_this_role(exc: Exception) -> bool:
    """The host refused something because the contract does not allow it to the agent's role."""
    return isinstance(exc, RTIInternalError) and "the contract allows" in str(exc)


class Checks:
    def __init__(self) -> None:
        # (what, held, detail); held is None if it could not be checked
        self.results: List[Tuple[str, Optional[bool], str]] = []

    def check(self, what: str, held: Optional[bool], detail: str = "") -> None:
        self.results.append((what, held, detail))

    async def refused(self, what: str, attempt: Awaitable, by: type) -> None:
        """The host must answer the attempt with this exception, or say that the contract does not allow it."""
        try:
            await attempt
        except Exception as exc:
            if not isinstance(exc, by) and not not_for_this_role(exc):
                self.check(what, False, f"it failed for another reason: {type(exc).__name__}: {exc}")
                return
            self.check(what, True, f"the host refuses: {exc}" if str(exc) else "the host refuses")
        else:
            self.check(what, False, "it was allowed")

    def broke_off(self, exc: Exception) -> None:
        """The run did not get to its end. DEBUG=1 shows where."""
        if os.getenv("DEBUG"):
            traceback.print_exception(type(exc), exc, exc.__traceback__)
        self.check("The run finished", False, f"{type(exc).__name__}: {exc}")

    @property
    def ok(self) -> bool:
        return bool(self.results) and all(held is not False for _, held, _ in self.results)

    def report(self, title: str) -> bool:
        print()
        print("=" * 72)
        print(title)
        print("=" * 72)
        for what, held, detail in self.results:
            print(f"  {'PASS' if held else 'SKIP' if held is None else 'FAIL'}  {what}" + (f"\n        {detail}" if detail else ""))
        return self.ok


__all__ = ["Checks", "AttributeNotOwned", "DeleteRightNotHeld", "not_for_this_role"]
