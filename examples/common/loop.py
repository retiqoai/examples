# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
The learning loop: many decisions over time, each one starting from what earlier ones taught.

A scenario is a sequence of real cases (quarterly reorders, payment runs, model rounds...)
handled by one proposing agent and several reviewing agents. Reviewers enforce the
organization's rules. When a reviewer objects, the proposer fixes the proposal and records
a Lesson in RetiQo: which check to run next time, and the facts it needs (a supplier's
minimum order, a verified bank account, a carrier's qualification...).

On every later case, the proposer reads all lessons from the shared record and applies the
ones that cover the case *before* proposing. Knowledge compounds: objections that happened
once stop recurring, and only genuinely new problems cost a review cycle.

Midway, the proposing agent is replaced. The replacement has no context of its own; it
catches up from the shared record, so the improvement does not reset.

Running the same cases with use_memory=False (the proposer ignores the record) is the
control: the same objections recur on every case.

What was approved is then carried out by another agent, which acts only on a lease that the host
issued after every reviewer signed (see clearing.py). At the end the example tries to cheat, and
checks that the host and the executor stop it and that a newcomer finds the whole record.
"""
import asyncio
import json
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from retiqo.rti.supplied_attributes import SuppliedAttributesFactory

from .checks import AttributeNotOwned, Checks, DeleteRightNotHeld
from .clearing import CARRIED_OUT, SHEET_FIELDS, Desk, Executor, LeaseDenied, field_of
from .ledger import APPROVE, APPROVED, AUDITOR, EXECUTOR, PROPOSER, REJECT, DecisionPolicy
from .records import DomainRecords
from .runtime import Agent, ExecutionSession

Case = Dict[str, object]
Terms = Dict[str, object]
Facts = Dict[str, object]


@dataclass
class Rule:
    """One organizational rule, enforced by the reviewer with `role`."""

    check: str
    role: str
    # (case, terms) -> reason the proposal breaks the rule, or None
    violated: Callable[[Case, Terms], Optional[str]]
    # (case, terms) -> facts worth remembering once the rule has been broken
    learn: Callable[[Case, Terms], Facts]
    # (case, facts) -> does a remembered lesson apply to this new case?
    covers: Callable[[Case, Facts], bool]
    # (case, terms, facts) -> terms that satisfy the rule
    fix: Callable[[Case, Terms, Facts], Terms]
    # facts -> the lesson in one sentence
    summary: Callable[[Facts], str]


@dataclass
class Participant:
    name: str
    actor_type: str
    role: str = ""


@dataclass
class Scenario:
    title: str
    workflow: str
    decision_prefix: str
    proposer: Participant
    reviewers: List[Participant]
    rules: List[Rule]
    cases: List[Case]
    base_terms: Callable[[Case], Terms]
    describe: Callable[[Terms], str]
    subject: Callable[[Case], str]
    # (case, terms) -> (expected, observed) for the Outcome record
    outcome: Callable[[Case, Terms], Tuple[str, str]]
    # Who carries out what was approved, and the intent of the lease it needs (see schema.scd)
    executor: Participant
    action: str
    # What the executor writes for it: (class name, attributes, (case, terms, decision_id) -> (object name, values)).
    # It adds the leaseId.
    domain_record: Tuple[str, List[str], Callable[[Case, Terms, str], Tuple[str, Dict[str, str]]]]
    review_cycle_days: int = 2
    # Replace the proposing agent before this decision (1-based); 0 disables the swap.
    swap_before_round: int = 0
    # It crashes instead of handing over. Its records must survive that.
    swap_is_a_crash: bool = False
    delay_cost_label: str = "delay cost"

    def rule(self, check: str) -> Rule:
        return next(r for r in self.rules if r.check == check)


@dataclass
class RoundMetrics:
    round: int
    period: str
    proposer: str
    lessons_known: int
    lessons_applied: int
    objections: int
    revisions: int
    first_pass: bool
    days: int
    delay_cost: float
    learned: List[str] = field(default_factory=list)


async def run_loop(scenario: Scenario, example_dir: Path, offline: bool, use_memory: bool = True,
                   verbose: bool = True, conversation: bool = False,
                   checks: Optional[Checks] = None, guest: Optional["Guest"] = None) -> List[RoundMetrics]:
    """Run every case. With conversation=True the agents also talk to each other through
    RetiQo, and a listening agent prints the exchange as a transcript. With checks, what is
    approved is also carried out, and the results of all checks are added to them. With a guest, another
    company's agent takes a role of the contract, and the first decision waits for it."""
    say = print if verbose and not conversation else (lambda *_: None)
    header = print if verbose else (lambda *_: None)
    session = ExecutionSession(example_dir, scenario.decision_prefix.lower(), offline,
                               execution_name=guest.execution if guest else "")
    session.guests = guest is not None
    policy = DecisionPolicy(required_roles={r.role for r in scenario.reviewers})
    metrics: List[RoundMetrics] = []
    acting: Optional[Acting] = None
    try:
        proposer = await session.join(scenario.proposer.name, scenario.proposer.actor_type, PROPOSER)
        reviewers = [(await session.join(p.name, p.actor_type, p.role), p.role) for p in scenario.reviewers]
        chat = Chat(enabled=conversation)
        if conversation:
            # A listener that only reads: it prints every message exactly as RetiQo delivered it.
            listener = await session.join("desk-log", "TranscriptListener", AUDITOR)
            listener.actor.on_message = print_message
        if checks is not None:
            acting = await Acting(scenario, session, checks, say, chat).open(proposer, reviewers)
        if verbose and not offline:
            print(f"To watch it, open the portal's Overview page: {session.execution_name}")
        for agent in session.agents:
            agent.memory.log = lambda *_: None  # the loop prints its own, shorter narration

        if guest is not None:
            await guest.arrive(proposer)

        for number, case in enumerate(scenario.cases, start=1):
            if scenario.swap_before_round and number == scenario.swap_before_round:
                proposer = await _replace_proposer(session, scenario, proposer, acting, say, header, chat)

            header(f"\n{'=' * 8} Decision {number} | {case['period']} | {scenario.subject(case)} {'=' * 8}"
                   if conversation else f"\nDecision {number} | {case['period']} | {scenario.subject(case)}")
            row = await _run_case(scenario, policy, number, case, proposer, reviewers,
                                  acting, use_memory, say, chat)
            metrics.append(row)
        if acting is not None:
            header("\nAll decided. Now the proposer turns against the others"
                   + (", and a newcomer reads the record." if guest is None else "."))
            await acting.attack(proposer, reviewers)
            await acting.audit(proposer, None if guest is None else reviewers[0][0])
        if guest is not None:
            await guest.look_around(proposer)
        return metrics
    finally:
        if acting is not None and acting.executor is not None:
            acting.executor.stop()
        await session.close()


async def _replace_proposer(session: ExecutionSession, scenario: Scenario, old: Agent, acting, say, header, chat) -> Agent:
    name = f"{scenario.proposer.name}-v2"
    crash = scenario.swap_is_a_crash and acting is not None
    header(f"\n--- {old.name} {'crashes; its standby' if crash else 'is replaced by'} {name} "
           f"{'takes over' if crash else '(new model, no local context)'} ---")
    # The host accepts each actor type once, and the old agent leaves only after the handover
    new = await session.join(name, scenario.proposer.actor_type + "V2", PROPOSER)
    new.memory.log = lambda *_: None
    known, decided = len(old.memory.ledger.lessons_by_id), len(old.memory.ledger.decisions)
    await new.memory.wait_for(lambda l: len(l.lessons_by_id) >= known and len(l.decisions) >= decided
                              and len(l.outcomes) >= len(old.memory.ledger.outcomes))
    say(f"    {name} recovered {known} lesson(s) and {decided} past decision(s) from the shared record")
    await chat.send(old, "desk", "HANDOVER", f"Handing over to {name}. Everything I learned is in the shared record.")
    await chat.send(new, "desk", "HELLO",
                    f"Taking over from {old.name}. I have no memory of my own; from the shared record I "
                    f"loaded {known} lesson(s) and {decided} past decision(s).")
    if crash:
        records = await new.memory.inherit(old.name)
        session.crash(old)
        say(f"    {name} is the heir of {records} record(s). The host hands them over when it gives up on {old.name}")
    else:
        await session.leave(old)
        records = await new.memory.adopt(old.name)
        if not await new.memory.taken_over(30):
            raise RuntimeError(f"{name} did not get all records of {old.name}")
        say(f"    {name} now looks after the {records} record(s) that {old.name} wrote")
    if acting is not None:
        await acting.admit(new, SHEET_FIELDS, "ActionResult")
        acting.predecessor = (old, records)
    return new


async def _run_case(scenario, policy, number, case, proposer: Agent, reviewers, acting,
                    use_memory, say, chat) -> RoundMetrics:
    ledger = proposer.memory.ledger
    decision_id = f"{scenario.decision_prefix}-{case['id']}"

    # 1. Start from the base proposal, then apply every remembered lesson that covers this case.
    lessons = ledger.lessons_for(scenario.workflow) if use_memory else []
    terms, applied = _apply_lessons(scenario, case, scenario.base_terms(case), lessons)
    if applied:
        say(f"    {len(lessons)} lesson(s) on record; {len(applied)} changed this plan:")
        for lesson in applied:
            say(f"      - {lesson.summary}")

    if use_memory:
        if not lessons:
            recall = "Checked the shared record: no lessons on file yet. Starting from the standard plan."
        elif not applied:
            recall = f"Checked the shared record: {len(lessons)} lesson(s) on file; none change this plan."
        else:
            recall = (f"Checked the shared record: {len(lessons)} lesson(s) on file; {len(applied)} apply here:\n"
                      + "\n".join(f"- {l.summary} (learned in {l.learned_from}, by {l.learned_by})"
                                   for l in applied))
        skipped = [l for l in lessons if l not in applied]
        if applied and skipped:
            recall += "\nOn file but not relevant to this case:\n" + "\n".join(f"- {l.summary}" for l in skipped)
        await chat.send(proposer, "desk", "RECALL", recall, decision_id)

    await proposer.memory.propose(
        decision_id, scenario.workflow, subject=scenario.subject(case),
        proposal=scenario.describe(terms),
        rationale="Base plan" + (f" with {len(applied)} lesson(s) applied" if applied else ""),
        terms=json.dumps(terms, sort_keys=True),
        applied_lessons=",".join(l.lesson_id for l in applied),
    )
    say(f"    proposed: {scenario.describe(terms)}")
    await chat.send(proposer, "desk", "PROPOSAL", f"Proposal v1: {scenario.describe(terms)}", decision_id)

    objections = revisions = 0
    learned: List[str] = []
    while True:
        version = ledger.decisions[decision_id].version
        if acting is not None:
            await acting.lay_out(proposer, decision_id)
        for agent, role in reviewers:
            await _review(scenario, case, agent, role, decision_id, version, say, chat, proposer.name, acting)
        await proposer.memory.wait_for(
            lambda l: len({r.role for r in l.reviews_for(decision_id, version)}) == len(reviewers))
        result = await proposer.memory.finalize(decision_id, policy)
        if result.approved:
            break

        if acting is not None:
            await acting.too_early(proposer, decision_id)

        # 2. Blocked: fix what the reviewers objected to, and remember it.
        await proposer.memory.wait_for(
            lambda l: all(o.check for o in l.objections_for(decision_id) if o.status == "OPEN"))
        open_objections = [o for o in ledger.objections_for(decision_id) if o.status == "OPEN"]
        order = {rule.check: i for i, rule in enumerate(scenario.rules)}
        for objection in sorted(open_objections, key=lambda o: order[o.check]):
            objections += 1
            rule = scenario.rule(objection.check)
            facts = rule.learn(case, terms)
            terms = rule.fix(case, terms, facts)
            summary = rule.summary(facts)
            known_before = len(ledger.lessons_by_id)
            await proposer.memory.record_lesson(scenario.workflow, rule.check, facts, summary, decision_id)
            if len(ledger.lessons_by_id) > known_before:
                learned.append(summary)
                say(f"    learned: {summary}")
                await chat.send(proposer, objection.raised_by, "LEARNED",
                                f"Understood. Fixing it and recording the lesson for next time: {summary}",
                                decision_id)
            else:
                say(f"    (already on record: {summary})")
                await chat.send(proposer, objection.raised_by, "ACK",
                                f"Understood; this is already on record: {summary}", decision_id)
        if use_memory:
            # A fix can change the plan (a different supplier, carrier or provider), so run
            # every known lesson again against the revised plan.
            terms, _ = _apply_lessons(scenario, case, terms, ledger.lessons_for(scenario.workflow))
        revisions += 1
        if revisions > 5:
            raise RuntimeError(f"{decision_id}: still blocked after 5 revisions; check the scenario's fixes")
        await proposer.memory.revise(decision_id, scenario.describe(terms),
                                     "Revised to address: " + ", ".join(o.check for o in open_objections),
                                     terms=json.dumps(terms, sort_keys=True))
        say(f"    revised v{version + 1}: {scenario.describe(terms)}")
        await chat.send(proposer, "desk", "PROPOSAL", f"Proposal v{version + 1}: {scenario.describe(terms)}",
                        decision_id)

    days = scenario.review_cycle_days * (1 + revisions)
    delay_cost = float(case.get("cost_per_day", 0)) * scenario.review_cycle_days * revisions
    verdict = "first time" if revisions == 0 else f"after {revisions} revision(s)"
    say(f"    APPROVED {verdict}, {days} days" + (f", {scenario.delay_cost_label} ${delay_cost:,.0f}" if delay_cost else ""))

    record_note = ""
    if acting is not None:
        record = await acting.carry_out(proposer, case, decision_id)
        record_note = (f" The host issued a lease; {scenario.executor.name} checked it and wrote "
                       f"{scenario.domain_record[0]} {record}, linked to {decision_id}.")
    await chat.send(proposer, "desk", "DONE",
                    f"All reviewers approved v{revisions + 1} "
                    + ("first time." if revisions == 0 else f"after {revisions} revision(s).") + record_note,
                    decision_id)

    expected, observed = scenario.outcome(case, terms)
    await proposer.memory.record_outcome(
        decision_id, expected=expected, observed=observed,
        variance=f"{revisions} revision(s), {days} days to approval",
        lesson="; ".join(learned),
    )
    return RoundMetrics(
        round=number, period=str(case["period"]), proposer=proposer.name,
        lessons_known=len(lessons) if use_memory else 0, lessons_applied=len(applied),
        objections=objections, revisions=revisions, first_pass=revisions == 0,
        days=days, delay_cost=delay_cost, learned=learned,
    )


class Acting:
    """Carrying out what was approved, with a lease, and checking that nothing else gets through."""

    def __init__(self, scenario: Scenario, session: ExecutionSession, checks: Checks, say, chat) -> None:
        self.scenario, self.session, self.checks, self.say, self.chat = scenario, session, checks, say, chat
        self.roles = [r.role for r in scenario.reviewers]
        self.desks: Dict[str, Desk] = {}  # by agent name
        self.sheets: Dict[str, str] = {}  # decision ID -> its current sign-off sheet
        self.leases: Dict[str, dict] = {}  # decision ID -> the lease it was carried out with
        self.executor: Optional[Executor] = None
        self.predecessor: Optional[Tuple[Agent, int]] = None  # who was replaced, and how many records it left
        self._cases = {f"{scenario.decision_prefix}-{c['id']}": c for c in scenario.cases}
        self._refused_early = False

    async def admit(self, agent: Agent, writes: List[str], hears: str = "") -> Desk:
        self.desks[agent.name] = await Desk(agent, self.roles).open(writes, hears)
        return self.desks[agent.name]

    async def open(self, proposer: Agent, reviewers) -> "Acting":
        await self.admit(proposer, SHEET_FIELDS, "ActionResult")
        for agent, role in reviewers:
            await self.admit(agent, [field_of(role)])
        agent = await self.session.join(self.scenario.executor.name, self.scenario.executor.actor_type, EXECUTOR)
        desk = await self.admit(agent, [CARRIED_OUT], "ActionOrder")
        class_name, attributes, _ = self.scenario.domain_record
        self.records = await DomainRecords(agent, class_name, attributes + ["leaseId"]).open(write=True)
        self.executor = Executor(desk, self.scenario.action, {role: a.device_id for a, role in reviewers},
                                 self._write_record, self.session.settings.host_url)
        return self

    async def _write_record(self, decision_id: str, terms: Terms, lease_id: str) -> str:
        name, values = self.scenario.domain_record[2](self._cases[decision_id], terms, decision_id)
        await self.records.write(name, {**values, "leaseId": lease_id})
        return name

    async def lay_out(self, proposer: Agent, decision_id: str) -> None:
        decision = proposer.memory.ledger.decisions[decision_id]
        self.sheets[decision_id] = await self.desks[proposer.name].lay_out(decision_id, decision.version, decision.terms)

    async def too_early(self, proposer: Agent, decision_id: str) -> None:
        """A reviewer objects. The first time, see what the host says to a proposer that does not wait."""
        if not self._refused_early:
            self._refused_early = True
            await self.checks.refused(f"No lease to {self.scenario.action} while a reviewer objects",
                                      self.desks[proposer.name].lease(self.scenario.action, self.sheets[decision_id]), LeaseDenied)

    async def carry_out(self, proposer: Agent, case: Case, decision_id: str) -> str:
        desk, sheet = self.desks[proposer.name], self.sheets[decision_id]
        terms = proposer.memory.ledger.decisions[decision_id].terms
        lease = await desk.lease(self.scenario.action, sheet)
        if not self.leases:
            made_up = {"id": str(uuid.uuid4()), "token": ""}
            answer = await desk.order(decision_id, sheet, terms, made_up)
            self.checks.check(f"{self.scenario.executor.name} does nothing without a real lease", not answer["done"], answer["detail"])
            changed = json.dumps({**json.loads(terms), "note": "changed after the approval"}, sort_keys=True)
            answer = await desk.order(decision_id, sheet, changed, lease)
            self.checks.check("Terms changed after the approval are not carried out", not answer["done"], answer["detail"])
        answer = await desk.order(decision_id, sheet, terms, lease)
        if not answer["done"]:
            raise RuntimeError(f"{self.scenario.executor.name} refused {decision_id}: {answer['detail']}")
        await proposer.rti.use_lease(lease["id"], lease["scope_hash"])
        self.leases[decision_id] = lease
        self.say(f"    {self.scenario.executor.name} carried it out with a lease: "
                 f"{self.scenario.domain_record[0]} {answer['detail']}")
        return answer["detail"]

    async def attack(self, proposer: Agent, reviewers) -> None:
        """The proposer has a valid login and wants to do without the others. Its agent even has all their roles."""
        checks, action, desk, rti = self.checks, self.scenario.action, self.desks[proposer.name], proposer.rti
        ledger = proposer.memory.ledger
        decision_id, lease = list(self.leases.items())[-1]
        terms, sheet = ledger.decisions[decision_id].terms, self.sheets[decision_id]

        await checks.refused("No second lease for what was carried out", desk.lease(action, sheet), LeaseDenied)
        await checks.refused("A used lease cannot be used again", rti.use_lease(lease["id"], lease["scope_hash"]), LeaseDenied)
        answer = await desk.order(decision_id, sheet, terms, lease)
        checks.check(f"{self.scenario.executor.name} does not take a used lease either", not answer["done"], answer["detail"])

        # Someone else's review: change it, delete it
        memory = proposer.memory
        review = next(h for h, (_, v) in memory._copies.items() if v.get("reviewId") and v["verdict"] == REJECT)
        verdict = SuppliedAttributesFactory.create()
        verdict.add(memory.attribute_handles["Review"]["verdict"], APPROVE.encode())
        await checks.refused("The proposer cannot turn a reviewer's no into a yes",
                             rti.update_attribute_values(review, verdict, b""), AttributeNotOwned)
        await checks.refused("The proposer cannot delete a review", rti.delete_object_instance(review, b""), DeleteRightNotHeld)
        await checks.refused("The proposer cannot sign for a reviewer", self._take(desk, sheet, self.roles[0]), AttributeNotOwned)

        # A decision nobody reviewed. The proposer signs it itself: it joins once more for each reviewer, in that role.
        forged = f"{self.scenario.decision_prefix}-FORGED-{uuid.uuid4().hex[:4]}"
        sheet = await desk.lay_out(forged, 1, terms)
        twins: List[Agent] = []
        try:
            for number, role in enumerate(self.roles):
                twin = await self.session.join(f"{proposer.name}-as-{role}", f"{self.scenario.proposer.actor_type}Twin{number}",
                                               role, twin_of=proposer)
                twin.memory.log = lambda *_: None
                twins.append(twin)
                await (await Desk(twin, self.roles).open([field_of(role)], "")).sign(role, forged, 1, terms)
            what = "One agent cannot sign for everybody, not even with all their roles"
            try:
                answer = await desk.order(forged, sheet, terms, await desk.lease(action, sheet))
                checks.check(what, False, "the host issued a lease" + ("" if answer["done"] else f", but {answer['detail']}"))
            except LeaseDenied as exc:
                checks.check(what, True, f"the host refuses: {exc}")
        finally:
            for twin in twins:
                await self.session.dismiss(twin)
        await rti.delete_object_instance(desk.sheets[sheet], b"")

    @staticmethod
    async def _take(desk: Desk, sheet: str, role: str) -> None:
        if not await desk.take(desk.sheets[sheet], field_of(role)):
            raise AttributeNotOwned("the field stays with its owner")

    async def audit(self, proposer: Agent, reader: Optional[Agent] = None) -> None:
        """An agent that joins last has to find everything, whoever wrote it and is gone by now.

        reader: if another company does the audit, one of the agents that are here already follows the leases instead."""
        checks, scenario = self.checks, self.scenario
        if self.predecessor:
            old, records = self.predecessor
            await self.session.settle()
            if scenario.swap_is_a_crash and not self.session.offline:
                print(f"\nWaiting for the host to give up on {old.name}, which crashed. "
                      "This takes up to two minutes, and nothing else happens meanwhile ...", flush=True)
            started = asyncio.get_running_loop().time()
            complete = await proposer.memory.taken_over(180)
            waited = asyncio.get_running_loop().time() - started
            how = "crashed" if scenario.swap_is_a_crash else "left"
            checks.check(f"The records of {old.name} outlive it", complete,
                         f"{proposer.name} looks after {records} of them since it {how}" + (f" (waited {waited:.0f} s)" if waited > 1 else ""))
            one = next((h for name, (kind, h, v) in proposer.memory._owned.items()
                        if kind == "Decision" and v["proposedBy"] == old.name), None)
            if one is not None:
                info = json.loads(await proposer.rti.get_object_info(one))
                checks.check("They still name their author", info["author"] == old.device_id, f"the host's word, not the record's")

        auditor = reader or await self.session.join("auditor", "Auditor", AUDITOR)
        auditor.memory.log = lambda *_: None
        class_name, attributes, _ = scenario.domain_record
        found = await DomainRecords(auditor, class_name, attributes + ["leaseId"]).open(write=False)
        want, have = proposer.memory.ledger, auditor.memory.ledger
        count = lambda l: sum(len(x) for x in (l.decisions, l.reviews, l.objections, l.outcomes, l.lessons_by_id))
        ledgers = [a.memory for a in self.session.agents]

        def complete() -> bool:
            return all(m.ledger.same_as(want) for m in ledgers) and found.records == self.records.records

        try:
            await auditor.memory.wait_for(lambda _: complete())
        except TimeoutError:
            pass
        checks.check("A newcomer finds the whole record" if reader is None else f"{reader.name} has the whole record", have.same_as(want) and found.records == self.records.records,
                     f"{count(have)} of {count(want)} records and {len(found.records)} of {len(self.records.records)} {class_name} entries")
        differ = [m.agent_name for m in ledgers if not m.ledger.same_as(want)]
        checks.check("All agents hold the same record", not differ, ", ".join(differ) or f"{len(ledgers)} agents")

        approved = {d for d, x in have.decisions.items() if x.status == APPROVED}
        used = 0
        for record in found.records.values():
            lease = json.loads(await auditor.rti.verify_lease(record["leaseId"])) if record.get("leaseId") else {}
            used += record.get("decisionId") in approved and lease.get("status") == "used" and lease.get("intent") == scenario.action
        checks.check(f"Every {class_name} traces back to an approved decision and a lease that was used",
                     used == len(found.records) == len(scenario.cases), f"{used} of {len(scenario.cases)}")
        executor = self.executor
        outside = executor.checked_outside == len(executor.done)
        checks.check(f"{scenario.executor.name} checked each lease without a RetiQo account", True if outside else None,
                     f"{executor.checked_outside} signatures, with the host's public keys" if outside else executor.why_not_outside)
        if executor.failure:
            checks.check(f"{scenario.executor.name} ran without errors", False, repr(executor.failure))


class Chat:
    """Messages between agents, sent through RetiQo as AgentMessage interactions."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    async def send(self, agent: Agent, to: str, kind: str, text: str, decision_id: str = "") -> None:
        if self.enabled:
            await agent.memory.message(to, kind, text, decision_id)


def print_message(message: Dict[str, str]) -> None:
    """Print one AgentMessage as a transcript line."""
    lines = message.get("text", "").split("\n")
    print(f"{message.get('fromAgent', '?')} -> {message.get('toAgent', '?')}  [{message.get('kind', '')}]")
    for line in lines:
        print(f"    {line}")


def _apply_lessons(scenario, case, terms, lessons):
    """Apply every lesson that covers this case, in the scenario's rule order (not the order
    lessons were learned), so fixes compose the same way every time."""
    applied = []
    for rule in scenario.rules:
        for lesson in (l for l in lessons if l.check == rule.check):
            facts = json.loads(lesson.facts)
            if rule.covers(case, facts):
                fixed = rule.fix(case, terms, facts)
                if fixed != terms:  # count a lesson only when it changed the plan
                    applied.append(lesson)
                terms = fixed
    return terms, applied


async def _review(scenario, case, agent: Agent, role: str, decision_id: str, version: int, say,
                  chat, proposer_name: str, acting=None):
    """A reviewer checks the current version against the rules it owns."""
    await agent.memory.wait_for(
        lambda l: decision_id in l.decisions and l.decisions[decision_id].version == version)
    ledger = agent.memory.ledger
    terms = json.loads(ledger.decisions[decision_id].terms)
    violations = {}
    for rule in scenario.rules:
        if rule.role == role:
            reason = rule.violated(case, terms)
            if reason:
                violations[rule.check] = reason

    mine = [o for o in ledger.objections_for(decision_id) if o.raised_by == agent.name and o.status == "OPEN"]
    for objection in mine:
        if objection.check not in violations:
            await agent.memory.resolve_objection(objection.objection_id, f"fixed in v{version}")
            await chat.send(agent, proposer_name, "RESOLVED",
                            f"[{objection.check}] fixed in v{version}. Objection withdrawn.", decision_id)
    already_open = {o.check for o in mine}
    for check, reason in violations.items():
        if check not in already_open:
            await agent.memory.object(decision_id, reason, blocking=True, check=check)
            say(f"    {agent.name} objected [{check}]: {reason}")
            await chat.send(agent, proposer_name, "OBJECTION", f"[{check}] {reason}", decision_id)

    if violations:
        await agent.memory.review(decision_id, role, REJECT, "; ".join(violations))
    else:
        checks = [rule.check for rule in scenario.rules if rule.role == role]
        if acting is not None:
            await acting.desks[agent.name].sign(role, decision_id, version, ledger.decisions[decision_id].terms)
        await agent.memory.review(decision_id, role, APPROVE, "meets " + role + " rules")
        await chat.send(agent, proposer_name, "APPROVED",
                        f"v{version} approved. Checked: {', '.join(checks)}.", decision_id)


class Guest:
    """An agent of another company in one role of the contract. That company starts it, for example with retiqo-agent."""

    def __init__(self, execution: str, role: str, wait_minutes: float) -> None:
        self.execution, self.role, self.wait_minutes = execution, role, wait_minutes
        self.device_id = ""  # who it is, once it is here

    async def _here(self, agent: Agent) -> Optional[dict]:
        us = json.loads(await agent.rti.get_self())["device_id"]
        members = json.loads(await agent.rti.list_actors())
        return next((m for m in members if m["role"] == self.role and m["device_id"] != us), None)

    async def arrive(self, agent: Agent) -> None:
        print(f"\nWaiting up to {self.wait_minutes:g} minutes for the {self.role}, whose company joins by this name of the "
              f"execution: {self.execution}", flush=True)
        deadline = asyncio.get_running_loop().time() + self.wait_minutes * 60
        while (member := await self._here(agent)) is None:
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError(f"no {self.role} joined {self.execution} within {self.wait_minutes:g} minutes")
            await asyncio.sleep(2)
        print(f"{member['name']} is here" + (f", from {member['company']}" if member.get("company") else ""))
        self.device_id = member["device_id"]

    async def look_around(self, agent: Agent) -> None:
        """Keep the execution open: with it, the records go."""
        there = "still sees all records" if await self._here(agent) else "is not connected any more"
        print(f"\nAll done. The {self.role} agent {there}. The records go when you end the execution.")
        if sys.stdin.isatty():
            # In a thread, so that the agents go on answering
            await asyncio.to_thread(input, "Press Enter to end it ... ")


async def run_with_guest(scenario: Scenario, example_dir: Path, guest: Guest) -> dict:
    """The decisions once, with another company's agent in one of the roles. Only against a host."""
    from .runtime import banner

    checks = Checks()
    banner(f"{scenario.title}: with an invited {guest.role}")
    try:
        await run_loop(scenario, example_dir, False, checks=checks, guest=guest)
    except Exception as exc:
        checks.broke_off(exc)
    return {"checks": checks, "ok": checks.report(f"{scenario.title}: checks")}


async def run_example(scenario: Scenario, example_dir: Path, offline: bool, conversation: bool = False) -> dict:
    """The whole example: with memory, the control without, the comparison and the checks."""
    from .runtime import banner

    checks = Checks()
    banner(f"{scenario.title}: with institutional memory")
    if conversation:
        print("Transcript of the messages the agents exchanged through RetiQo, as a listening agent received them.")
    result = {"checks": checks, "ok": False}
    try:
        with_memory = await run_loop(scenario, example_dir, offline, conversation=conversation, checks=checks)
        banner(f"{scenario.title}: replayed without institutional memory (control)")
        print("(same cases; the proposer ignores the shared record)")
        without = await run_loop(scenario, example_dir, offline, use_memory=False, verbose=False)
        result.update(compare(scenario, with_memory, without), per_round=with_memory)
        if not offline:
            simulated = [await run_loop(scenario, example_dir, True, use_memory=m, verbose=False) for m in (True, False)]
            checks.check("The host gives the same decisions and figures as the simulation",
                         [with_memory, without] == simulated, f"{len(with_memory)} decisions, with and without memory")
    except Exception as exc:
        checks.broke_off(exc)
    result["ok"] = checks.report(f"{scenario.title}: checks")
    return result


def compare(scenario: Scenario, with_memory: List[RoundMetrics], without: List[RoundMetrics]) -> dict:
    """Print the round-by-round comparison and return the totals."""
    print()
    print("=" * 96)
    print(f"{scenario.title}: with institutional memory vs without")
    print("=" * 96)
    header = (f"{'#':>5}  {'period':<10} {'lessons known':>13} {'applied':>7} "
              f"{'objections':>10} {'revisions':>9} {'days':>5}   | {'without memory: objections':>26} {'days':>5}")
    print(header)
    print("-" * len(header))
    for a, b in zip(with_memory, without):
        swap = "  <- new agent" if a.proposer.endswith("-v2") and (a.round == 1 or with_memory[a.round - 2].proposer != a.proposer) else ""
        print(f"{a.round:>5}  {a.period:<10} {a.lessons_known:>13} {a.lessons_applied:>7} "
              f"{a.objections:>10} {a.revisions:>9} {a.days:>5}   | {b.objections:>26} {b.days:>5}{swap}")

    def totals(rows):
        return {
            "objections": sum(r.objections for r in rows),
            "revisions": sum(r.revisions for r in rows),
            "days": sum(r.days for r in rows),
            "delay_cost": sum(r.delay_cost for r in rows),
            "first_pass": sum(1 for r in rows if r.first_pass),
            "lessons": sum(len(r.learned) for r in rows),
        }

    t_with, t_without = totals(with_memory), totals(without)
    print("-" * len(header))
    print(f"{'total':>5}  {'':<10} {t_with['lessons']:>13} {'':>7} {t_with['objections']:>10} "
          f"{t_with['revisions']:>9} {t_with['days']:>5}   | {t_without['objections']:>26} {t_without['days']:>5}")
    n = len(with_memory)
    print()
    print(f"Approved first time: {t_with['first_pass']}/{n} with memory, {t_without['first_pass']}/{n} without")
    print(f"Days spent in review: {t_with['days']} with memory, {t_without['days']} without")
    if t_with["delay_cost"] or t_without["delay_cost"]:
        print(f"{scenario.delay_cost_label.capitalize()}: ${t_with['delay_cost']:,.0f} with memory, "
              f"${t_without['delay_cost']:,.0f} without")
    return {"with_memory": t_with, "without_memory": t_without, "rounds": n}
