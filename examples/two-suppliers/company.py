# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
What the three companies' programs have in common: their settings, and an agent that takes part in the order.

Each company runs its program on its own, with an account and an agent of its own. A program knows nothing of the others
but what the host shows its agent.
"""
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))

# First: it checks the version of the SDK
from common.runtime import LOST_AGENT_SECONDS, REPO_ROOT, ExecutionSession, Settings, close_online, issuer_of, resign

from retiqo import ContractMismatch
from retiqo.exceptions import ActorAlreadyExecutionMember, RTIException
from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory

from common.actor import MinimalActor
from common.checks import Checks

COMPANIES = ("buyer", "frames", "motors")
DEFAULT_EXECUTION = "pump-skid-order"
PACE = 1.0          # seconds to think, so that people can follow on the live map
ANSWER = 2          # minutes for the others to do their part, once everybody is there
OTHER_CONTRACT = "0" * 64
EARLIER_RUN = "waits for the host to give up on an earlier run that was cut off, up to three minutes"


# --- settings ----------------------------------------------------------------------------------------------------

def settings_file(company: str) -> Path:
    return REPO_ROOT / f".env.{company}"


def read_settings(company: str) -> Dict[str, str]:
    """The company's own settings, and only these: with those of another one, an agent would act for the wrong company."""
    path = settings_file(company)
    if not path.exists():
        raise SystemExit(f"{path.name} is missing. Run: python examples/two-suppliers/configure.py {company}")
    values = {}
    for line in path.read_text().splitlines():
        name, equals, value = line.strip().partition("=")
        if equals and not name.startswith("#"):
            values[name.strip()] = value.strip()
    needed = ["RETIQO_HOST_URL", "RETIQO_APP_ID", "RETIQO_DEVICES_FILE", "RETIQO_CREDENTIALS_FILE", "RETIQO_CONTRACT_SHA256"]
    missing = [n for n in needed + (["RETIQO_CONTRACT_ID"] if company == "buyer" else []) if not values.get(n)]
    if missing:
        raise SystemExit(f"{path.name} lacks {', '.join(missing)}. Run: python examples/two-suppliers/configure.py {company}")
    return values


# --- an agent ----------------------------------------------------------------------------------------------------

class OrderActor(MinimalActor):
    """Hands what the host reports to the agent."""

    def __init__(self, member: "Member") -> None:
        super().__init__(member.name)
        self.member = member

    async def discover_object_instance(self, the_object, the_object_class, object_name) -> None:
        self.member.discovered(the_object, the_object_class, object_name)

    async def reflect_attribute_values(self, the_object, the_attributes, user_supplied_tag) -> None:
        self.member.reflected(the_object, [(h, bytes(v).decode()) for h, v in the_attributes])

    async def provide_attribute_value_update(self, the_object, the_attributes) -> None:
        self.member.later(self.member.provide(the_object))

    async def attribute_ownership_acquisition_notification(self, the_object, secured_attributes) -> None:
        self.member.answered(the_object, True)

    async def attribute_ownership_unavailable(self, the_object, the_attributes) -> None:
        if list(the_attributes):
            self.member.answered(the_object, False)


class LastChecks(Checks):
    """Keeps the last result of each check: a supplier may have to start over with a new execution."""

    def check(self, what: str, held: Optional[bool], detail: str = "") -> None:
        self.results = [r for r in self.results if r[0] != what] + [(what, held, detail)]


class Member:
    """One company's agent in the order. Subclasses say what it does."""

    #: The company's name in .env.<company>, the role it was invited for, and what its agent writes, by class
    company = ""
    role = ""
    writes: Dict[str, List[str]] = {}
    answer_minutes: float = ANSWER

    def __init__(self, name: str) -> None:
        self.name = name
        self.env = read_settings(self.company)
        self.settings = Settings(host_url=self.env["RETIQO_HOST_URL"], app_id=self.env["RETIQO_APP_ID"],
                                 devices_file=REPO_ROOT / self.env["RETIQO_DEVICES_FILE"],
                                 credentials_file=REPO_ROOT / self.env["RETIQO_CREDENTIALS_FILE"])
        self.fingerprint = self.env["RETIQO_CONTRACT_SHA256"].lower()
        self.execution = self.env.get("RETIQO_EXECUTION") or DEFAULT_EXECUTION
        self.issuer = self.env.get("RETIQO_ISSUER") or issuer_of(self.settings.host_url)
        self.checks = LastChecks()
        self.actor = OrderActor(self)
        self.rti = self.transport = None
        self.me: Dict[str, str] = {}
        self._started = time.monotonic()
        self._tasks: set = set()
        self.joined = False
        self.forget()

    def forget(self) -> None:
        """Nothing is known of the execution yet."""
        self.state: Dict[str, Dict[str, Dict[str, str]]] = {}  # class -> object -> attribute -> value
        self._objects: Dict[int, tuple] = {}
        self._handles: Dict[str, int] = {}
        self._mine: Dict[str, Dict[str, str]] = {}
        self._claims: Dict[int, asyncio.Future] = {}
        self._changed = asyncio.Event()
        self._failure: Optional[BaseException] = None

    def say(self, what: str) -> None:
        print(f"{time.monotonic() - self._started:6.1f}s  {what}", flush=True)

    # Joining

    async def connect(self) -> None:
        session = ExecutionSession(EXAMPLE_DIR, self.execution, offline=False, settings=self.settings)
        self.rti, self.transport, self.public_key = await session.connect(self.name)

    async def join(self, contract: Optional[str]) -> None:
        deadline, told = time.monotonic() + LOST_AGENT_SECONDS, False
        while not self.joined:
            try:
                await self.rti.join_state_channel_execution(self.name, self.execution, self.public_key, self.actor, contract=contract,
                                                             role=self.role)
                self.joined = True
            except ActorAlreadyExecutionMember:
                # This program was killed, and the host has not given up on its connection yet
                if time.monotonic() > deadline:
                    raise
                if not told:
                    self.say(EARLIER_RUN)
                    told = True
                await asyncio.sleep(5)

    async def join_only_the_contract_we_accepted(self) -> None:
        """First with the fingerprint of another contract, to see that the check works."""
        try:
            await self.join(OTHER_CONTRACT)
        except ContractMismatch:
            self.checks.check("My agent does not stay in an execution with another contract", True,
                              "with the fingerprint of another one it left again")
        else:
            self.checks.check("My agent does not stay in an execution with another contract", False, "it stayed")
            await self.leave()
        await self.join(self.fingerprint)
        self.me = json.loads(await self.rti.get_self())
        await self._read_contract()

    async def _read_contract(self) -> None:
        """The contract comes from the host, and its fingerprint was just checked. So no copy of it is needed here."""
        scd = json.loads(json.loads(await self.rti.get_contract())["scd"])
        self.classes = {c["name"]: c for c in scd["entities"][0]["entities"]}
        self.class_handle, self.attribute = {}, {}
        for name, c in self.classes.items():
            handle = self.class_handle[name] = await self.rti.get_object_class_handle(f"ObjectRoot.{name}")
            self.attribute[name] = {a["name"]: await self.rti.get_attribute_handle(a["name"], handle) for a in c["attributes"]}
        for name, attributes in self.writes.items():
            await self.rti.publish_object_class(self.class_handle[name], self.handles(name, attributes))
        for name in self.classes:
            readable = self.readable(name)
            if readable:
                self.state[name] = {}
                await self.rti.subscribe_object_class_attributes(self.class_handle[name], self.handles(name, readable))
                # What was written before this agent came
                await self.rti.request_class_attribute_value_update(self.class_handle[name], self.handles(name, readable))

    def readable(self, cls: str) -> List[str]:
        """What the contract lets this role read. The host refuses a subscription to anything else."""
        return [a["name"] for a in self.classes[cls]["attributes"] if self.role in a.get("read", [self.role])]

    def handles(self, cls: str, attributes: List[str]):
        return AttributeHandleSetFactory.create([self.attribute[cls][a] for a in attributes])

    async def members(self) -> List[Dict[str, str]]:
        return json.loads(await self.rti.list_actors())

    async def leave(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self.joined:
            self.joined = False
            await resign(self)
        self.forget()

    async def disconnect(self) -> None:
        if self.transport is not None:
            await self.leave()
            await close_online(self)

    # Shared state

    def discovered(self, handle: int, class_handle: int, name: str) -> None:
        cls = next((c for c, h in self.class_handle.items() if h == class_handle), None)
        if cls in self.state:
            self._objects[handle] = (cls, name)
            self._handles[name] = handle
            self.state[cls].setdefault(name, {})

    def reflected(self, handle: int, values) -> None:
        if handle in self._objects:
            cls, name = self._objects[handle]
            names = {h: a for a, h in self.attribute[cls].items()}
            self.state[cls][name].update({names[h]: v for h, v in values})
            self._changed.set()

    async def until(self, true: Callable[[], object], what: str, seconds: Optional[float] = None):
        """Wait until shared state is as it should be. Returns what ``true`` returned."""
        seconds = self.answer_minutes * 60 if seconds is None else seconds
        deadline = time.monotonic() + seconds
        while True:
            self._changed.clear()
            result = true()
            if result:
                return result
            if self._failure:
                raise self._failure
            if time.monotonic() > deadline:
                raise TimeoutError(f"waited {seconds:.0f} s for {what}")
            try:
                await asyncio.wait_for(self._changed.wait(), 1)
            except asyncio.TimeoutError:
                pass

    async def register(self, cls: str, name: str, **values: str) -> None:
        handle = await self.rti.register_object_instance(self.class_handle[cls], name)
        self._objects[handle] = (cls, name)
        self._handles[name] = handle
        self.state.setdefault(cls, {}).setdefault(name, {})
        await self.write(cls, name, **values)

    async def write(self, cls: str, name: str, **values: str) -> None:
        supplied = SuppliedAttributesFactory.create()
        for attribute, value in values.items():
            supplied.add(self.attribute[cls][attribute], str(value).encode())
        await self.rti.update_attribute_values(self._handles[name], supplied, b"")
        self._mine.setdefault(name, {}).update(values)
        self.state[cls][name].update({a: str(v) for a, v in values.items()})

    async def provide(self, handle: int) -> None:
        """Somebody joined and asks for what is there."""
        cls, name = self._objects.get(handle, (None, None))
        if self._mine.get(name):
            await self.write(cls, name, **self._mine[name])

    async def take(self, cls: str, name: str, *attributes: str) -> None:
        """Become the one who writes these attributes of another agent's object. The host allows it only to their roles."""
        handle = self._handles[name]
        answer = self._claims[handle] = asyncio.get_running_loop().create_future()
        try:
            await self.rti.attribute_ownership_acquisition_if_available(handle, self.handles(cls, list(attributes)))
            if not await asyncio.wait_for(answer, 15):
                raise RuntimeError(f"another agent writes {', '.join(attributes)} of {name} already")
        finally:
            self._claims.pop(handle, None)

    def answered(self, handle: int, got_it: bool) -> None:
        answer = self._claims.get(handle)
        if answer and not answer.done():
            answer.set_result(got_it)

    def later(self, work) -> None:
        """Do something that a callback cannot wait for."""
        async def guarded():
            try:
                await work
            except Exception as exc:
                self._failure = exc
                self._changed.set()

        task = asyncio.ensure_future(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def think(self) -> None:
        await asyncio.sleep(PACE)

    async def refused(self, what: str, attempt: Awaitable, why: str, by: type = RTIException) -> None:
        """The host must refuse this attempt, and for the reason that is meant here."""
        try:
            await attempt
        except by as exc:
            self.checks.check(what, why in str(exc), "the host says: " + str(exc).replace("RTI internal error: ", ""))
        else:
            self.checks.check(what, False, "it was allowed")

    async def cannot_write(self, what: str, cls: str, *attributes: str) -> None:
        await self.refused(what, self.rti.publish_object_class(self.class_handle[cls], self.handles(cls, list(attributes))), "may not write")

    async def cannot_read(self, what: str, cls: str, *attributes: str) -> None:
        await self.refused(what, self.rti.subscribe_object_class_attributes(
            self.class_handle[cls], self.handles(cls, list(attributes))), "may not read")

    # A run

    async def take_part(self, wait_minutes: float) -> None:
        raise NotImplementedError

    async def clean_up(self) -> None:
        """What is left to do, also if the run broke off."""


class Outsider:
    """A system outside RetiQo that acts only on a lease: it has no account, only the issuer and the contract it agreed to."""

    def __init__(self, member: Member, intent: str) -> None:
        self.issuer, self.contract, self.intent = member.issuer, member.fingerprint, intent
        self.unable = ""  # why it cannot check anything

    async def check(self, lease: dict, scope: str, contract: Optional[str] = None):
        """The checked lease. Raises LeaseRejected, or returns None if it cannot check here."""
        try:
            from retiqo.verify import IssuerUnavailable, verify_lease
        except ImportError as exc:
            self.unable = str(exc)
            return None
        if not lease.get("token"):
            self.unable = "the host issues leases without a token"
            return None
        try:
            return await asyncio.get_running_loop().run_in_executor(None, lambda: verify_lease(
                lease["token"], issuer=self.issuer, intent=self.intent, scope=scope, live=True, contract=contract or self.contract))
        except (IssuerUnavailable, RuntimeError) as exc:  # RuntimeError: the cryptography package is missing or too old
            self.unable = f"{exc}. The checks need: pip install \"retiqo[verify]\""
            return None


async def run(member: Member, options) -> int:
    """Take part, say what held and leave. 0 if everything did."""
    member.answer_minutes = options.answer
    try:
        await member.connect()
        await member.take_part(options.wait)
    except asyncio.CancelledError:  # Ctrl-C
        member.checks.check("The run finished", False, "it was stopped")
    except Exception as exc:
        member.checks.broke_off(exc)
    finally:
        try:
            await member.clean_up()
        finally:
            await member.disconnect()
    who = f"{member.me['company'] or 'This company'}, as {member.role}" if member.me else member.name
    return 0 if member.checks.report(f"{who}: checks") else 1


def add_arguments(parser) -> None:
    sys.stdout.reconfigure(line_buffering=True)
    parser.add_argument("--wait", type=float, default=30, metavar="MINUTES", help="how long to wait for the other companies (30)")
    parser.add_argument("--answer", type=float, default=ANSWER, metavar="MINUTES",
                        help=f"how long the others may take for each step ({ANSWER}). Give people more")

