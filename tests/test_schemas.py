# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""Every example's State Channel Definition is valid and carries the shared memory model."""
import importlib.util
import json
from pathlib import Path

import pytest

from common.clearing import CARRIED_OUT, SHEET_FIELDS, field_of
from common.ledger import ACTION_INTERACTIONS, MEMORY_CLASSES, MEMORY_INTERACTIONS

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SCHEMAS = sorted(EXAMPLES.glob("*/schema.scd"))


def test_every_example_has_a_schema():
    examples = {p.name for p in EXAMPLES.iterdir() if (p / "main.py").exists()}
    assert examples == {p.parent.name for p in SCHEMAS}


# These have records of their own instead of the shared memory model
OWN_MODEL = {"payment-run"}


@pytest.mark.parametrize("schema_path", [p for p in SCHEMAS if p.parent.name not in OWN_MODEL], ids=lambda p: p.parent.name)
def test_schema_declares_memory_model(schema_path):
    scd = json.loads(schema_path.read_text())
    object_root = next(e for e in scd["entities"] if e["name"] == "ObjectRoot")
    classes = {e["name"]: [a["name"] for a in e.get("attributes", [])] for e in object_root["entities"]}
    for name, attributes in MEMORY_CLASSES.items():
        assert classes.get(name) == attributes, f"{name} out of date; run tools/sync_memory_schema.py"

    interaction_root = next(i for i in scd["interactions"] if i["name"] == "InteractionRoot")
    interactions = {i["name"]: i.get("parameters", []) for i in interaction_root["interactions"]}
    for name, parameters in MEMORY_INTERACTIONS.items():
        assert interactions.get(name) == parameters, f"{name} out of date; run tools/sync_memory_schema.py"


DECISION_EXAMPLES = [p for p in SCHEMAS if p.parent.name not in OWN_MODEL | {"performance-test"}]


@pytest.mark.parametrize("schema_path", DECISION_EXAMPLES, ids=lambda p: p.parent.name)
def test_the_host_wants_every_reviewer_to_sign(schema_path):
    spec = importlib.util.spec_from_file_location("example", schema_path.parent / "main.py")
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    scenario, scd = example.SCENARIO, json.loads(schema_path.read_text())
    fields = [field_of(r.role) for r in scenario.reviewers]
    classes = {e["name"]: [a["name"] for a in e["attributes"]] for e in scd["entities"][0]["entities"]}
    assert classes["SignOff"] == SHEET_FIELDS + fields + [CARRIED_OUT]
    assert classes[scenario.domain_record[0]] == scenario.domain_record[1] + ["leaseId"]
    interactions = {i["name"]: i["parameters"] for i in scd["interactions"][0]["interactions"]}
    assert all(interactions[name] == parameters for name, parameters in ACTION_INTERACTIONS.items())

    (rule,), (predicate,) = scd["lease_rules"], scd["predicates"]
    assert rule["intent"] == scenario.action and rule["predicate"] == predicate["name"]
    assert predicate["definition"]["all"] == (
        [{"entity": "SignOff", "attribute": f, "equals": "APPROVE"} for f in fields]
        + [{"not": {"entity": "SignOff", "attribute": CARRIED_OUT, "equals": "yes"}}])
