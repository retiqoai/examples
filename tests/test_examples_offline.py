# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""Run every example end to end against the in-process simulation and check that knowledge
compounds: with institutional memory, recurring problems stop costing review cycles."""
import asyncio
import contextlib
import importlib.util
import io
import re
from pathlib import Path

import pytest

from retiqo import LeaseDenied

from common.clearing import Desk, Executor, field_of
from common.loop import run_example
from common.memory import InstitutionalMemory
from common.runtime import ExecutionSession

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
LOOP_EXAMPLES = [
    "enterprise-multi-agent",
    "supply-chain-coordination",
    "ai-agent-marketplace",
    "federated-learning",
    "treasury-approvals",
    "options-hedging",
]


def _load(example: str):
    spec = importlib.util.spec_from_file_location(f"example_{example.replace('-', '_')}",
                                                  EXAMPLES / example / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(example: str) -> dict:
    with contextlib.redirect_stdout(io.StringIO()):
        return asyncio.run(_load(example).run(offline=True))


@pytest.mark.parametrize("example", LOOP_EXAMPLES)
def test_memory_reduces_objections_and_review_time(example):
    result = _run(example)
    with_memory, without = result["with_memory"], result["without_memory"]
    assert with_memory["objections"] < without["objections"]
    assert with_memory["days"] < without["days"]
    assert with_memory["first_pass"] > without["first_pass"]


@pytest.mark.parametrize("example", LOOP_EXAMPLES)
def test_knowledge_accumulates_and_survives_the_agent_swap(example):
    rounds = _run(example)["per_round"]
    known = [r.lessons_known for r in rounds]
    assert known == sorted(known), "lessons on record never shrink"
    assert known[-1] > known[0]
    swapped = [i for i, r in enumerate(rounds) if r.proposer.endswith("-v2")]
    assert swapped, "the proposing agent is replaced partway through"
    first_new = swapped[0]
    assert rounds[first_new].lessons_known == rounds[first_new - 1].lessons_known + len(rounds[first_new - 1].learned)
    # The last decision goes through first time: everything it needs was learned earlier.
    assert rounds[-1].first_pass
    # Every lesson was learned exactly once; recurring problems were prevented, not re-learned.
    learned = [summary for r in rounds for summary in r.learned]
    assert len(learned) == len(set(learned))


@pytest.mark.parametrize("example", LOOP_EXAMPLES)
def test_all_checks_pass(example):
    result = _run(example)
    failed = [what for what, held, _ in result["checks"].results if held is False]
    assert not failed and result["ok"]
    assert len(result["checks"].results) == 16


def _checks_with_other_rules(tmp_path, change) -> list:
    """Run the treasury example with a contract that has a hole. Returns the checks that fail."""
    schema = (EXAMPLES / "treasury-approvals" / "schema.scd").read_text()
    changed = change(schema)
    assert changed != schema
    (tmp_path / "schema.scd").write_text(changed)
    module = _load("treasury-approvals")
    with contextlib.redirect_stdout(io.StringIO()):
        result = asyncio.run(run_example(module.SCENARIO, tmp_path, offline=True))
    assert not result["ok"]
    return [what for what, held, _ in result["checks"].results if held is False]


def test_a_rule_that_forgets_a_reviewer_is_noticed(tmp_path):
    comparison = '{"entity": "SignOff", "attribute": "controls", "equals": "APPROVE"},'
    assert _checks_with_other_rules(tmp_path, lambda s: s.replace(comparison, "").replace('"SignOff.controls", ', "")) == [
        "No lease to settle_invoice while a reviewer objects"]


def test_a_rule_that_allows_it_twice_is_noticed(tmp_path):
    assert _checks_with_other_rules(tmp_path, lambda s: s.replace('"equals": "yes"', '"equals": "never"')) == [
        "No second lease for what was carried out"]


def test_an_executor_that_does_not_look_at_the_lease_is_noticed(monkeypatch):
    async def fine(self, order):
        self._checked_outside = False

    monkeypatch.setattr(Executor, "_lease_problem", fine)
    assert not _run("treasury-approvals")["ok"]


def _without_different_agents(schema: str) -> str:
    return re.sub(r'\{"different_agents": \[[^\]]*\]\},', "", schema)


def _signs_alone(result) -> str:
    return next(detail for what, _, detail in result["checks"].results if what.startswith("One agent cannot sign for everybody"))


def test_a_rule_that_lets_one_agent_sign_for_all_is_noticed(tmp_path, monkeypatch):
    schema = (EXAMPLES / "treasury-approvals" / "schema.scd").read_text()
    assert _without_different_agents(schema) != schema
    (tmp_path / "schema.scd").write_text(_without_different_agents(schema))

    def run() -> dict:
        with contextlib.redirect_stdout(io.StringIO()):
            return asyncio.run(run_example(_load("treasury-approvals").SCENARIO, tmp_path, offline=True))

    result = run()
    assert not result["ok"]
    # Then it is up to the executor, which knows who the reviewers are
    assert "the controls signature is not from the controls reviewer" in _signs_alone(result)

    async def the_reviewer(self, sheet, field):
        return next(d for r, d in executors[-1].signers.items() if field_of(r) == field)

    executors = []
    init = Executor.__init__
    monkeypatch.setattr(Executor, "__init__", lambda self, *a: (executors.append(self), init(self, *a))[1])
    monkeypatch.setattr(Desk, "owner", the_reviewer)
    assert not run()["ok"]


def test_what_the_simulation_does_not_allow_a_role():
    """The same as a host: see what the roles in schema.scd let an agent do."""
    async def run():
        session = ExecutionSession(EXAMPLES / "treasury-approvals", "test", offline=True)
        proposer = await session.join("p", "P", "proposer")
        auditor = await session.join("a", "A", "auditor")
        controls = await session.join("c", "C", "controls")
        await proposer.memory.propose("D-1", "w", "s", "p", "r")
        for attempt in (auditor.memory.propose("D-2", "w", "s", "p", "r"), controls.memory.propose("D-2", "w", "s", "p", "r"),
                        proposer.memory.object("D-1", "no"), auditor.memory.message("desk", "HELLO", "hi")):
            with pytest.raises(RuntimeError, match="NotPublished|the contract allows"):
                await attempt
        with pytest.raises(LeaseDenied, match="the role controls may not get a lease"):
            await controls.rti.request_lease("settle_invoice", "", "x")
        assert (await controls.memory.object("D-1", "no")).raised_by == "c"
        await session.close()

    with contextlib.redirect_stdout(io.StringIO()):
        asyncio.run(run())


def test_an_error_of_the_executor_does_not_pass_for_a_refusal(monkeypatch):
    problem, orders = Executor._lease_problem, []

    async def broken(self, order):
        orders.append(order)
        if len(orders) == 2:  # the one with other terms, which it should refuse
            raise ValueError("broken")
        return await problem(self, order)

    monkeypatch.setattr(Executor, "_lease_problem", broken)
    result = _run("treasury-approvals")
    assert not result["ok"]
    assert "Terms changed after the approval are not carried out" not in [w for w, held, _ in result["checks"].results if held]


def test_records_that_nobody_takes_over_are_noticed(monkeypatch):
    async def nothing(self, agent_name):
        return 0

    monkeypatch.setattr(InstitutionalMemory, "adopt", nothing)
    monkeypatch.setattr(InstitutionalMemory.wait_for, "__defaults__", (1.0, 0.02))  # it waits in vain
    result = _run("treasury-approvals")
    assert "A newcomer finds the whole record" in [what for what, held, _ in result["checks"].results if held is False]


def test_performance_test_offline():
    with contextlib.redirect_stdout(io.StringIO()):
        result = asyncio.run(_load("performance-test").run(offline=True, records=50, concurrency=10))
    assert result["arrived"] == 50
    assert result["lost_percent"] == 0
    assert result["ok"]


def test_options_hedging_transcript_shows_the_conversation():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        asyncio.run(_load("options-hedging").run(offline=True))
    transcript = out.getvalue()
    # Messages travel through RetiQo and are printed by the listening agent.
    assert "trading-agent -> desk  [PROPOSAL]" in transcript
    assert "[OBJECTION]" in transcript and "[LEARNED]" in transcript
    # The replacement agent announces what it inherited and cites where each lesson came from.
    assert "trading-agent-v2 -> desk  [HELLO]" in transcript
    assert "(learned in HEDGE-W01, by trading-agent)" in transcript
