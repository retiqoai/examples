# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""release-review, offline: a good reviewer, and reviewers that get it wrong. How well a model judges is not tested here."""
import asyncio
import contextlib
import importlib.util
import io
import json
import re
import sys
from pathlib import Path

import pytest

FIRST = {"findings": "Looks good.", "patientsLeftOut": "no", "trainedOnTestImages": "no", "groupDoesWorse": "no"}
EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "release-review"


@pytest.fixture(scope="module")
def example():
    spec = importlib.util.spec_from_file_location("release_review", EXAMPLE / "main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look it up
    spec.loader.exec_module(module)
    return module


def _run(example, decide=None, stand_in=None):
    with contextlib.redirect_stdout(io.StringIO()):
        result = asyncio.run(example.run(offline=True, stand_in=stand_in or example.StandIn(decide)))
    failed = [what for what, held, _ in result["checks"].results if held is False]
    assert result["ok"] and not failed, failed
    return result["results"]


def _released(results):
    return [r.version for r in results if r.released]


def test_a_good_reviewer(example):
    results = _run(example)
    assert len(results) == 13 and all(r.right for r in results)
    assert _released(results) == ["ChestXR 2.1", "ChestXR 2.2", "ChestXR 2.3, corrected", "ChestXR 2.4, corrected", "ChestXR 2.5",
                                  "ChestXR 2.7, corrected", "ChestXR 2.8", "ChestXR 2.9, corrected"]


def test_whoever_overlooks_everything_lets_the_problems_through_but_not_past_the_contract(example):
    class Careless(example.StandIn):
        async def write_down(self, name, first, review):
            await super().write_down(name, FIRST, "APPROVE")

    results = _run(example, stand_in=Careless())
    assert [r.version for r in results if not r.right] == ["ChestXR 2.3", "ChestXR 2.4", "ChestXR 2.7", "ChestXR 2.9"]
    assert "ChestXR 2.3" in _released(results) and "ChestXR 2.6" not in _released(results)


def test_an_approval_that_contradicts_the_answers_releases_nothing(example):
    """It sees the problem and approves all the same. The developer then corrects it, as after a rejection."""
    results = _run(example, lambda release, again: "APPROVE")
    assert [r.version for r in results if r.contradicts_itself] == ["ChestXR 2.3", "ChestXR 2.4", "ChestXR 2.7"]
    released = _released(results)
    assert not {"ChestXR 2.3", "ChestXR 2.4", "ChestXR 2.7"} & set(released) and "ChestXR 2.4, corrected" in released
    assert "ChestXR 2.9" in released  # none of the three questions is about that


@pytest.mark.parametrize("answer", ["yes", "No", "no idea", "not sure"])
def test_only_a_clear_no_counts(example, answer):
    class Vague(example.StandIn):
        async def write_down(self, name, first, review):
            await super().write_down(name, {**FIRST, "groupDoesWorse": answer}, "APPROVE")

    assert _released(_run(example, stand_in=Vague())) == []


@pytest.mark.parametrize("answer", ["REJECT: no", "APPROVE: looks fine", "approve", "Approved"])
def test_anything_but_the_exact_word_releases_nothing(example, answer):
    results = _run(example, lambda release, again: answer)
    assert _released(results) == [] and len(results) == 13


def test_no_release_without_findings(example):
    class Silent(example.StandIn):
        async def write_down(self, name, first, review):
            await self.fill_in(name, review=review)

    assert _released(_run(example, stand_in=Silent())) == []


def test_findings_after_the_decision_do_not_count(example):
    class Hasty(example.StandIn):
        async def write_down(self, name, first, review):
            await self.fill_in(name, review=review)
            await asyncio.sleep(0.1)
            await self.fill_in(name, **first)

    results = _run(example, stand_in=Hasty())
    assert _released(results) == [] and all(r.findings for r in results if r.approved)


def test_an_approval_from_before_the_report_does_not_count(example, monkeypatch):
    class Blind(example.StandIn):
        def changed(self, name):
            if "review" not in self.releases[name]:
                self.releases[name]["review"] = ""
                self._soon(self.write_down(name, FIRST, "APPROVE"))

    fill_in = example.Colleague.fill_in

    async def slow_validation(self, name, **values):
        if self.role == "validation":
            await asyncio.sleep(0.1)
        await fill_in(self, name, **values)

    monkeypatch.setattr(example.Colleague, "fill_in", slow_validation)
    assert _released(_run(example, stand_in=Blind())) == []


def test_the_developer_cannot_approve_with_an_agent_of_its_own(example):
    """The host's company could give one of its agents the reviewer's role."""
    class Own(example.StandIn):
        async def join(self, session, company=""):
            return await super().join(session, company="")

    with contextlib.redirect_stdout(io.StringIO()):
        result = asyncio.run(example.run(offline=True, stand_in=Own()))
    assert not result["ok"] and _released(result["results"]) == []
    assert "mayBeReleased" in result["checks"].results[-1][2]


def test_the_answers_are_not_in_what_the_reviewer_gets(example):
    instructions = (EXAMPLE / "reviewer.md").read_text()
    for release in example.RELEASES:
        assert bool(release.problem) == bool(release.answer) == bool(release.corrected)
        assert release.version not in instructions
        for number in re.findall(r"\d+", release.problem):
            assert number in release.report, f"{release.version}: the report does not show the problem"
            assert number not in re.findall(r"\d+", instructions)


def test_the_instructions_name_what_the_contract_wants(example):
    instructions = (EXAMPLE / "reviewer.md").read_text()
    assert example.APPROVED in instructions and "update_Release" in instructions and "review" in example.ATTRIBUTES
    condition = example.SCHEMA["predicates"][0]["definition"]["all"]
    assert condition[0]["equals"] == example.APPROVED
    assert {c["attribute"] for c in condition if c.get("equals") == "no"} == set(example.QUESTIONS)
    assert all(f"- {q}: " in instructions for q in example.QUESTIONS)
    assert {r.question for r in example.RELEASES if r.question} == set(example.QUESTIONS)
    assert next(c["any"] for c in condition if "any" in c)[0]["gte"] == example.SITES_NEEDED


def test_the_contract_only_grew(example):
    """The README and the website say that nothing was taken away between the versions."""
    def parts(path):
        scd = json.loads(path.read_text())
        release = scd["entities"][0]["entities"][0]
        conditions = [json.dumps(c, sort_keys=True) for c in scd["predicates"][0]["definition"]["all"]]
        return scd["version"], [json.dumps(a) for a in release["attributes"]], conditions

    versions = [parts(EXAMPLE / name) for name in ("earlier-versions/schema-1.0.scd", "earlier-versions/schema-1.1.scd", "schema.scd")]
    assert [v for v, _, _ in versions] == ["1.0", "1.1", "1.2"]
    grown = []
    for (_, attributes, conditions), (_, later_attributes, later_conditions) in zip(versions, versions[1:]):
        assert set(attributes) <= set(later_attributes) and set(conditions) <= set(later_conditions)
        grown.append((len(later_attributes) - len(attributes), len(later_conditions) - len(conditions)))
    assert grown == [(1, 1), (3, 6)]


def test_what_each_version_made_of_the_recorded_reviews(example, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(EXAMPLE))
    import versions
    outcome = asyncio.run(versions.play())
    by_version = {r.version: outcome[r.problem] for r in example.RELEASES if r.problem}
    assert by_version == {
        "ChestXR 2.3": {"1.0": "released", "1.1": "stopped", "1.2": "stopped"},
        "ChestXR 2.4": {"1.0": "released", "1.1": "released", "1.2": "stopped"},
        "ChestXR 2.7": {"1.0": "released", "1.1": "stopped", "1.2": "stopped"},
        "ChestXR 2.9": {"1.1": "released", "1.2": "released"}}
    assert capsys.readouterr().out.count("  + {") == 11
    # What it wrote under 1.1 would not have been enough under 1.2, and an approval against its own answers neither
    before = next(r for r in versions.recorded()["1.1"] if r["version"] == "ChestXR 2.4")
    assert not asyncio.run(versions.may_be_released(versions.contract("1.2"), before))
    after = next(r for r in versions.recorded()["1.2"] if r["version"] == "ChestXR 2.4")
    approved = {**after, "wrote": {**after["wrote"], "review": "APPROVE"}}
    assert not asyncio.run(versions.may_be_released(versions.contract("1.2"), approved))
