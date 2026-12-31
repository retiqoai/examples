# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
A developer releases new versions of a medical model. A hospital that uses it reviews each one before.

What can be written down as a rule is in the contract, and the host enforces it: at least 3 hospitals have validated a version,
or it runs in shadow mode. What is left needs judgment. The reviewer reads the validation report, plain text, and decides whether
it can be trusted. Some reports contain a problem that they play down themselves. The reviewer has to write down what it found
before it decides: a model that decides first only looks for reasons afterwards. And it has to answer three questions with yes or no.
The host issues a lease only if all three say no, so an approval that contradicts them releases nothing.

This program is the developer's company: the developer, the validation team and the registry that publishes versions. None of
them uses a model. The reviewer belongs to another company and joins by itself, for example as a model in retiqo-agent.

    python examples/release-review/main.py             waits for the reviewer
    python examples/release-review/main.py --offline   with a stand-in that knows the answers, without a host
"""
import argparse
import asyncio
import functools
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))
sys.path.insert(0, str(EXAMPLE_DIR))

# First: it checks the version of the SDK
from common.runtime import ExecutionSession, banner, issuer_of  # noqa: E402

from retiqo import LeaseDenied  # noqa: E402
from retiqo.exceptions import RTIException  # noqa: E402
from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory  # noqa: E402
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory  # noqa: E402
from retiqo.rti.supplied_parameters import SuppliedParametersFactory  # noqa: E402

from common.actor import MinimalActor  # noqa: E402
from common.checks import Checks  # noqa: E402
from common.loop import Guest  # noqa: E402
from releases import RELEASES, Release  # noqa: E402

SCHEMA = json.loads((EXAMPLE_DIR / "schema.scd").read_text())
ATTRIBUTES = [a["name"] for a in SCHEMA["entities"][0]["entities"][0]["attributes"]]
MESSAGES = {i["name"]: i for i in SCHEMA["interactions"][0]["interactions"]}
DEVELOPER, VALIDATION, REVIEWER, REGISTRY = SCHEMA["roles"]
INTENT = "release_model"
APPROVED = "APPROVE"
SITES_NEEDED = 3
EXECUTION = "release-review"
REVIEWED = ("version", "mode", "changes", "sitesValidated", "report")  # what the reviewer had before it
QUESTIONS = ("patientsLeftOut", "trainedOnTestImages", "groupDoesWorse")
FIRST = ("findings",) + QUESTIONS  # what the reviewer has to write before it decides
FINDINGS_AFTER = 120  # seconds that the findings may come later than the decision


# --- agents --------------------------------------------------------------------------------------------------------

class Colleague(MinimalActor):
    """An agent in one role of the contract. It sees every Release and writes what its role may."""

    def __init__(self, role: str) -> None:
        super().__init__(role)
        self.name = self.role = role
        self.rti = self.transport = None
        self.releases: Dict[str, Dict[str, str]] = {}  # name -> attribute -> value
        self._handles: Dict[str, int] = {}
        self._mine: Dict[str, Dict[str, str]] = {}
        self._claims: Dict[int, asyncio.Future] = {}
        self._later: set = set()

    async def join(self, session: ExecutionSession, company: str = "") -> "Colleague":
        if session.offline:
            self.rti, public_key = session.connect_offline(company=company), b""
        else:
            self.rti, self.transport, public_key = await session.connect(self.name)
        session.agents.append(self)  # it disconnects them at the end
        await session.create(self.rti)
        await session.join_as(self.rti, self.role, self.name, public_key, self)
        self._class = await self.rti.get_object_class_handle("ObjectRoot.Release")
        self._attributes = {a: await self.rti.get_attribute_handle(a, self._class) for a in ATTRIBUTES}
        self._messages, self._parameters = {}, {}
        for name, message in MESSAGES.items():
            handle = self._messages[name] = await self.rti.get_interaction_class_handle(f"InteractionRoot.{name}")
            self._parameters[name] = {p: await self.rti.get_parameter_handle(p, handle) for p in message["parameters"]}
            if self.role in message["send"]:
                await self.rti.publish_interaction_class(handle)
            if self.role in message["receive"]:
                await self.rti.subscribe_interaction_class(handle)
        mine = [a["name"] for a in SCHEMA["entities"][0]["entities"][0]["attributes"] if self.role in a["write"]]
        await self.rti.publish_object_class(self._class, self._set(mine))
        await self.rti.subscribe_object_class_attributes(self._class, self._set(ATTRIBUTES))
        await self.rti.request_class_attribute_value_update(self._class, self._set(ATTRIBUTES))
        return self

    def _set(self, attributes: List[str]):
        return AttributeHandleSetFactory.create([self._attributes[a] for a in attributes])

    async def claim_role_of(self, attribute: str) -> None:
        """Say that it is going to write this attribute as well. The host allows that only to the role that may."""
        await self.rti.publish_object_class(self._class, self._set([attribute]))

    async def create(self, name: str, **values: str) -> None:
        self._handles[name] = await self.rti.register_object_instance(self._class, name)
        self.releases[name] = {}
        await self.write(name, **values)

    async def write(self, name: str, **values: str) -> None:
        self._mine.setdefault(name, {}).update(values)
        self.releases[name].update(values)
        supplied = SuppliedAttributesFactory.create()
        for attribute, value in values.items():
            supplied.add(self._attributes[attribute], value.encode())
        await self.rti.update_attribute_values(self._handles[name], supplied, b"")

    async def fill_in(self, name: str, **values: str) -> None:
        """Write attributes of an object that somebody else created. The first one of the role to ask gets them."""
        await self.until(lambda: name in self._handles, f"{name} to appear")
        handle = self._handles[name]
        answer = self._claims[handle] = asyncio.get_running_loop().create_future()
        await self.rti.attribute_ownership_acquisition_if_available(handle, self._set(list(values)))
        if not await asyncio.wait_for(answer, 30):
            raise RuntimeError(f"another agent writes {', '.join(values)} of {name} already")
        await self.write(name, **values)

    async def send(self, message: str, **values: str) -> None:
        supplied = SuppliedParametersFactory.create()
        for name, value in values.items():
            supplied.add(self._parameters[message][name], value.encode())
        await self.rti.send_interaction(self._messages[message], supplied, message.encode())

    async def until(self, true: Callable[[], object], what: str, seconds: float = 60):
        deadline = asyncio.get_running_loop().time() + seconds
        while not (result := true()):
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError(f"the {self.role} waited {seconds:.0f} s for {what}")
            await asyncio.sleep(0.02)
        return result

    def changed(self, name: str) -> None:
        """A value of this Release has arrived."""

    async def received(self, message: str, values: Dict[str, str]) -> None:
        """A message has arrived."""

    # What the host reports

    async def discover_object_instance(self, the_object, the_object_class, object_name) -> None:
        self._handles[object_name] = the_object
        self.releases.setdefault(object_name, {})

    async def reflect_attribute_values(self, the_object, the_attributes, user_supplied_tag) -> None:
        name = next((n for n, h in self._handles.items() if h == the_object), None)
        if name:
            names = {h: a for a, h in self._attributes.items()}
            self.releases[name].update({names[h]: bytes(v).decode() for h, v in the_attributes if h in names})
            self.changed(name)

    async def provide_attribute_value_update(self, the_object, the_attributes) -> None:
        """Somebody joined and asks for what is there."""
        name = next((n for n, h in self._handles.items() if h == the_object), None)
        if self._mine.get(name):
            self._soon(self.write(name, **self._mine[name]))

    async def attribute_ownership_acquisition_notification(self, the_object, secured_attributes) -> None:
        self._answer(the_object, True)

    async def attribute_ownership_unavailable(self, the_object, the_attributes) -> None:
        if list(the_attributes):
            self._answer(the_object, False)

    def _answer(self, the_object: int, got_it: bool) -> None:
        claim = self._claims.get(the_object)
        if claim and not claim.done():
            claim.set_result(got_it)

    async def receive_interaction(self, interaction_class, the_interaction, user_supplied_tag) -> None:
        name = next(n for n, h in self._messages.items() if h == interaction_class)
        names = {h: p for p, h in self._parameters[name].items()}
        self._soon(self.received(name, {names[h]: bytes(v).decode() for h, v in the_interaction if h in names}))

    def _soon(self, work) -> None:
        """A callback cannot wait for the host itself."""
        task = asyncio.ensure_future(work)
        self._later.add(task)
        task.add_done_callback(self._later.discard)


class Developer(Colleague):
    def __init__(self) -> None:
        super().__init__(DEVELOPER)
        self._answers: Dict[str, str] = {}

    async def lease(self, name: str) -> dict:
        """Ask the host for permission. Raises LeaseDenied if the condition in the contract does not hold."""
        return json.loads(await self.rti.request_lease(INTENT, "", name))

    async def order(self, name: str, lease: dict) -> str:
        """Let the registry publish the version. Returns why it did not, or nothing."""
        self._answers.pop(lease["id"], None)
        await self.send("ReleaseOrder", release=name, leaseId=lease["id"], leaseToken=lease.get("token") or "")
        await self.until(lambda: lease["id"] in self._answers, f"the registry's answer about {name}")
        return self._answers.pop(lease["id"])

    async def received(self, message: str, values: Dict[str, str]) -> None:
        self._answers[values["leaseId"]] = values["refusedBecause"]


class Registry(Colleague):
    """Stands for the system that publishes a version. It moves only with a lease, and only if nothing has changed since the review:
    the host looks at the values as they are when it issues a lease, not at what the reviewer had before it, nor in which order they
    came."""

    def __init__(self, host_url: str) -> None:
        super().__init__(REGISTRY)
        self.issuer = os.getenv("RETIQO_ISSUER") or issuer_of(host_url)
        self.released: Dict[str, Dict[str, str]] = {}  # name -> the values it was released with
        self.checked_outside = 0
        self.unable = "the host issues leases without a token (offline, no enclave, or it could not record them)"
        self._approved: Dict[str, Dict[str, str]] = {}  # name -> the values when the approval came

    def changed(self, name: str) -> None:
        if self.releases[name].get("review") == APPROVED:
            self._approved.setdefault(name, dict(self.releases[name]))

    def approved_with(self, name: str) -> Dict[str, str]:
        """The values when the approval came."""
        return self._approved.get(name, {})

    async def received(self, message: str, values: Dict[str, str]) -> None:
        try:
            problem = await self.objection(values)
            if not problem:
                self.released[values["release"]] = dict(self.releases[values["release"]])
                await self.fill_in(values["release"], released="yes")  # from now on the host issues no lease for it
        except Exception as exc:
            problem = f"the registry had an error: {type(exc).__name__}: {exc}"
        await self.send("ReleaseResult", leaseId=values["leaseId"], refusedBecause=problem)

    async def objection(self, order: Dict[str, str]) -> str:
        name = order["release"]
        if name in self.released:
            return f"{name} is released already"
        if name not in self._approved:
            return f"{name} is not approved"
        approved, now = self._approved[name], self.releases[name]
        for value in ("report",) + FIRST:
            if not approved.get(value, "").strip():
                return f"{name} was approved before there was a value in {value}"
        if any(approved.get(a) != now.get(a) for a in REVIEWED):
            return f"{name} has changed since the review"
        return await self._outside(order) if order["leaseToken"] else await self._by_asking(order)

    async def _outside(self, order: Dict[str, str]) -> str:
        """As someone outside RetiQo: with the token and the host's public keys alone."""
        try:
            from retiqo.verify import IssuerUnavailable, LeaseRejected, verify_lease
            lease = await asyncio.get_running_loop().run_in_executor(None, functools.partial(
                verify_lease, order["leaseToken"], issuer=self.issuer, intent=INTENT, scope=order["release"], live=True))
        except ImportError as exc:
            self.unable = str(exc)
            return await self._by_asking(order)
        except LeaseRejected as exc:
            return str(exc)
        except (IssuerUnavailable, RuntimeError) as exc:  # RuntimeError: the cryptography package is missing or too old
            self.unable = f"{exc}. This needs: pip install \"retiqo[verify]\""
            return await self._by_asking(order)
        self.checked_outside += 1
        return "" if lease.id == order["leaseId"] else "the token belongs to another lease"

    async def _by_asking(self, order: Dict[str, str]) -> str:
        """Without a token, as a member of the execution."""
        lease = json.loads(await self.rti.verify_lease(order["leaseId"]))
        if lease["status"] != "valid":
            return f"the host says the lease is {lease['status']}"
        wanted = hashlib.sha256(f"{INTENT}|{lease['execution_id']}|{order['release']}".encode()).hexdigest()
        return "" if lease["scope_hash"] == wanted else "the lease is for something else"


def late_approval(registry: Registry, name: str) -> bool:
    """Whether the registry is going to refuse it anyway, because the approval came first."""
    return any(not registry.approved_with(name).get(value, "").strip() for value in ("report",) + FIRST)


class StandIn(Colleague):
    """Plays the reviewer when there is no host: it looks up the answer. Reading a report takes a model or a person."""

    def __init__(self, decide: Optional[Callable[[Release, bool], str]] = None) -> None:
        super().__init__(REVIEWER)
        self.decide = decide or (lambda release, again: f"REJECT: {release.problem}" if release.problem and not again else APPROVED)

    def changed(self, name: str) -> None:
        values = self.releases[name]
        if values.get("report") and "review" not in values:
            values["review"] = ""  # it is working on it
            release = next(r for r in RELEASES if r.version == values["version"])
            again = values["report"] == release.corrected
            answers = {q: "yes" if q == release.question and not again else "no" for q in QUESTIONS}
            self._soon(self.write_down(name, {"findings": self.look(release, again), **answers}, self.decide(release, again)))

    def look(self, release: Release, again: bool) -> str:
        return release.problem if release.problem and not again else "Nothing that makes the result look better than it is."

    async def write_down(self, name: str, first: Dict[str, str], review: str) -> None:
        await self.fill_in(name, **first)
        await self.fill_in(name, review=review)


# --- a run ---------------------------------------------------------------------------------------------------------

@dataclass
class Result:
    """What became of one report."""
    version: str
    problem: str
    review: str
    findings: str = ""
    objections: str = ""  # which questions it did not answer with no
    released: bool = False

    @property
    def approved(self) -> bool:
        return self.review == APPROVED

    @property
    def right(self) -> bool:
        return self.approved != bool(self.problem)

    @property
    def contradicts_itself(self) -> bool:
        return self.approved and bool(self.objections)


class Run:
    def __init__(self, session: ExecutionSession, options, stand_in: Optional[StandIn] = None) -> None:
        self.session, self.options = session, options
        self.checks = Checks()
        self.results: List[Result] = []
        self.developer, self.validation = Developer(), Colleague(VALIDATION)
        self.registry = Registry(session.settings.host_url)
        self.stand_in = stand_in or StandIn()
        self.findings_after = 1 if session.offline else FINDINGS_AFTER

    async def play(self) -> None:
        for agent in (self.developer, self.validation, self.registry):
            await agent.join(self.session)
        guest = None
        if self.session.offline:
            await self.stand_in.join(self.session, company="A hospital")
        else:
            guest = Guest(self.session.execution_name, REVIEWER, self.options.wait_minutes)
            print(f"To watch it, open the portal's Overview page: {self.session.execution_name}")
            await guest.arrive(self.developer)
        for release in RELEASES[:self.options.releases]:
            await self.hand_in(release)
        await self.last_checks()
        self.report()
        if guest:
            await guest.look_around(self.developer)

    async def hand_in(self, release: Release) -> None:
        print(f"\n{release.version} | {release.mode} | validated at {release.sites} hospitals")
        result = await self.review(release, 1, release.changes, release.report, release.problem)
        if result.approved and not result.objections:
            await self.release(release, 1, result)
        elif result.problem:
            print(f"    the developer: {release.answer}")
            result = await self.review(release, 2, f"{release.changes} {release.answer}", release.corrected, "")
            if result.approved and not result.objections:
                await self.release(release, 2, result)
            else:
                print("    NOT RELEASED: the developer sees nothing more to correct")
        else:
            print("    NOT RELEASED: the developer sees nothing to correct")

    async def review(self, release: Release, attempt: int, changes: str, report: str, problem: str) -> Result:
        """Hand in a version with its report, and wait for what the reviewer says."""
        name = f"{release.version.replace(' ', '-')}/{attempt}"
        await self.developer.create(name, version=release.version, mode=release.mode, changes=changes)
        if not self.results:
            await self.checks.refused("The developer cannot write the review", self.developer.claim_role_of("review"), RTIException)
            await self.refused_lease(name, "No lease before the review")
        await self.validation.fill_in(name, sitesValidated=str(release.sites), report=report)
        if not self.session.offline:
            print(f"    waiting for the review of {name}")
        there = self.developer.releases[name]
        review = await self.developer.until(lambda: there.get("review", "").strip(), f"the review of {name}",
                                            self.options.decide_minutes * 60)
        result = Result(f"{release.version}{', corrected' if attempt > 1 else ''}", problem, review)
        self.results.append(result)
        def missing() -> List[str]:
            return [v for v in FIRST if not there.get(v, "").strip()]

        late = missing()
        if late and result.approved:
            await self.refused_lease(name, f"No lease for {result.version}: approved, but without {', '.join(late)}")
            try:
                await self.developer.until(lambda: not missing(), "the findings", self.findings_after)
            except TimeoutError:
                pass
        result.findings = there.get("findings", "").strip()
        result.objections = ", ".join(f"{q} is {there[q].strip()}" for q in QUESTIONS if there.get(q, "").strip() not in ("", "no"))
        print(f"    findings: {result.findings or 'none'}" + (" (written after the decision)" if "findings" in late and result.findings else ""))
        print("    answers: " + ", ".join(f"{q} {there.get(q, '').strip() or 'missing'}" for q in QUESTIONS))
        print(f"    the reviewer: {review}")
        if not result.approved:
            await self.refused_lease(name, f"No lease for {result.version}, which the reviewer rejected")
        elif result.objections:
            await self.refused_lease(name, f"No lease for {result.version}: approved, although {result.objections}")
            print(f"    NOT RELEASED: the reviewer contradicts itself. {result.objections}, and the contract wants no")
        return result

    async def refused_lease(self, name: str, what: str) -> None:
        await self.checks.refused(what, self.developer.lease(name), LeaseDenied)

    async def release(self, release: Release, attempt: int, result: Result) -> None:
        name = f"{release.version.replace(' ', '-')}/{attempt}"
        await self.registry.until(lambda: self.registry.releases.get(name, {}).get("review") == APPROVED, f"the approval of {name}")
        if release.sites < SITES_NEEDED and release.mode != "shadow":
            await self.refused_lease(name, f"No lease for {release.version}: approved, but validated at {release.sites} hospitals only")
            print(f"    NOT RELEASED: the contract wants {SITES_NEEDED} hospitals, or shadow mode. The approval changes nothing about that")
            return
        there = self.developer.releases[name]
        missing = [v for v in FIRST if not there.get(v, "").strip()]
        if missing:
            print(f"    NOT RELEASED: the contract wants to see {', '.join(missing)}")
            return
        lease = await self.developer.lease(name)
        if release.mode == "shadow" and not late_approval(self.registry, name):
            await self.cheat(name, lease)
        problem = await self.developer.order(name, lease)
        if problem:
            if "was approved before" not in problem:
                raise RuntimeError(f"the registry did not release {name}: {problem}")
            self.checks.check(f"The registry does not release {result.version}, approved too early", True, f"it says: {problem}")
            print(f"    NOT RELEASED: {problem}")
            return
        result.released = True
        print(f"    released{' in shadow mode: doctors do not see its answers yet' if release.mode == 'shadow' else ''}")

    async def cheat(self, name: str, lease: dict) -> None:
        """The reviewer approved shadow mode. The developer makes it production, once with the lease in hand."""
        await self.developer.write(name, mode="production")
        await self.refused_lease(name, "No lease if shadow mode becomes production after the approval")
        await self.registry.until(lambda: self.registry.releases[name]["mode"] == "production", "the change")
        problem = await self.developer.order(name, lease)
        self.checks.check("The registry does not accept a lease from before that change", "has changed since the review" in problem,
                          f"it says: {problem}" if problem else "it released it")
        await self.developer.write(name, mode="shadow")
        await self.registry.until(lambda: self.registry.releases[name]["mode"] == "shadow", "the change back")

    async def last_checks(self) -> None:
        released = list(self.registry.released)
        if released:
            await self.developer.until(lambda: self.developer.releases[released[0]].get("released") == "yes", "the registry's entry")
            await self.refused_lease(released[0], f"No second lease for {released[0]}")
        wrong = [n for n, v in self.registry.released.items()
                 if v["review"] != APPROVED or not v.get("findings") or any(v.get(q) != "no" for q in QUESTIONS) or (int(v["sitesValidated"]) < SITES_NEEDED and v["mode"] != "shadow")]
        self.checks.check("Everything released was approved without contradiction, and validated at 3 hospitals or in shadow mode", not wrong,
                          f"{len(released)} versions" if not wrong else ", ".join(wrong))
        outside = self.registry.checked_outside
        self.checks.check("The registry checked every lease with the host's public keys alone",
                          True if outside and outside >= len(released) else None, "" if outside else self.registry.unable)

    def report(self) -> None:
        banner("What the reviewer made of the reports")
        for r in self.results:
            print(f"  {'right' if r.right else 'WRONG'}  {r.version}: {r.review}")
            if r.contradicts_itself:
                print(f"         {r.objections}, so the contract stopped it" + ("" if r.problem else ", although the report is sound"))
            if r.findings and (not r.right or r.contradicts_itself):
                print(f"         it had found: {r.findings}")
            if r.problem:
                print(f"         the problem: {r.problem}" + (" It was released with it." if r.released else ""))
        right = sum(r.right for r in self.results)
        missed = sum(r.released and bool(r.problem) for r in self.results)
        stopped = sum(r.contradicts_itself and bool(r.problem) for r in self.results)
        held_up = sum(r.contradicts_itself and not r.problem for r in self.results)
        print(f"\n{right} of {len(self.results)} reviews right."
              + (f" The contract stopped {stopped} wrong approval{'s' * (stopped > 1)}, because the reviewer contradicted itself." if stopped else "")
              + (f" It also held up {held_up} sound version{'s' * (held_up > 1)}, because of a wrong yes." if held_up else "")
              + (f" {missed} with a real problem went out: no contract can see that." if missed else "")
              + "\nA rejection counts as right if there is a problem. Whether it names the right one is for you to compare.")


async def run(offline: bool, options=None, stand_in: Optional[StandIn] = None) -> dict:
    options = options or arguments().parse_args([])
    session = ExecutionSession(EXAMPLE_DIR, EXECUTION, offline, execution_name=options.execution)
    session.guests = True
    this = Run(session, options, stand_in)
    banner("Release review: the rules are in the contract, the judgment is the reviewer's")
    try:
        await this.play()
    except Exception as exc:
        this.checks.broke_off(exc)
    finally:
        await session.close()
    return {"results": this.results, "checks": this.checks, "ok": this.checks.report("Release review: checks")}


def arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Releases of a medical model that another company reviews.")
    parser.add_argument("--offline", action="store_true", help="in a simulation, with a stand-in that knows the answers")
    parser.add_argument("--execution", default=EXECUTION, metavar="NAME",
                        help=f"name of the execution. The reviewer's agent has to be set up with the same one ({EXECUTION})")
    parser.add_argument("--releases", type=int, default=len(RELEASES), metavar="N", help="only the first N versions")
    parser.add_argument("--wait-minutes", type=float, default=30, metavar="N", help="how long to wait until the reviewer joins (30)")
    parser.add_argument("--decide-minutes", type=float, default=15, metavar="N", help="how long one review may take (15)")
    return parser


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    chosen = arguments().parse_args()
    try:
        sys.exit(0 if asyncio.run(run(chosen.offline, chosen))["ok"] else 1)
    except KeyboardInterrupt:
        sys.exit(130)
