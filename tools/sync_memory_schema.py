# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Keep the institutional-memory classes identical in every example's schema.scd.

The memory model (Decision, Review, Objection, Outcome and their notifications) is defined
once in examples/common/ledger.py, and so is which role writes and sends them. Run this after
changing it, or after changing the reviewers' fields of a sign-off sheet:

    python tools/sync_memory_schema.py

Each field of a sign-off sheet stands for the reviewer with that role. The fields themselves, the
domain classes and what a lease is for stay as they are.
"""
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Load ledger.py on its own so this tool runs without the RetiQo SDK installed.
_spec = importlib.util.spec_from_file_location("ledger", ROOT / "examples" / "common" / "ledger.py")
_ledger = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ledger)
PROPOSER, EXECUTOR, AUDITOR, REVIEWERS = _ledger.PROPOSER, _ledger.EXECUTOR, _ledger.AUDITOR, _ledger.REVIEWERS
MEMORY_CLASSES = _ledger.MEMORY_CLASSES
MEMORY_INTERACTIONS = _ledger.MEMORY_INTERACTIONS
ACTION_INTERACTIONS = _ledger.ACTION_INTERACTIONS


SHEET_FIELDS = ["decisionId", "version", "terms"]  # the proposer's, see clearing.py
CARRIED_OUT = "carriedOut"


def role_of(field: str) -> str:
    """The reviewer that signs in this field: vendorCompliance is for vendor-compliance."""
    return re.sub(r"[A-Z]", lambda m: "-" + m.group().lower(), field)


def restricted(name: str, attributes, writers) -> dict:
    """A class that these roles create and write."""
    return {"name": name, "create": writers, "attributes": [{"name": a, "write": writers} for a in attributes]}


def compact(text: str) -> str:
    """Lists of names, and objects of a few fields, each on a line of its own if they fit."""
    def one_line(match):
        line = re.sub(r"\s*\n\s*", " ", match.group())
        line = re.sub(r"([\[{]) ", r"\1", re.sub(r" ([\]}])", r"\1", line))
        return line if len(line) <= 110 else match.group()

    text = re.sub(r'\[[^\[\]{}]*\]', one_line, text)
    return re.sub(r'\{[^{}]*\}', one_line, text)


def sync(schema_path: Path) -> bool:
    scd = json.loads(schema_path.read_text())
    object_root = next(e for e in scd["entities"] if e["name"] == "ObjectRoot")
    interaction_root = next(i for i in scd["interactions"] if i["name"] == "InteractionRoot")

    domain_entities = [e for e in object_root["entities"] if e["name"] not in MEMORY_CLASSES]
    sheet = next((e for e in domain_entities if e["name"] == "SignOff"), None)
    shared = dict(MEMORY_INTERACTIONS)
    if sheet is None:  # performance-test: one agent writes everything
        scd["roles"] = ["writer", "reader"]

        def names(_) -> list:
            return ["writer"]
    else:
        shared.update(ACTION_INTERACTIONS)
        reviewers = {a["name"]: role_of(a["name"]) for a in sheet["attributes"]
                     if a["name"] not in SHEET_FIELDS + [CARRIED_OUT]}
        scd["roles"] = [PROPOSER, *reviewers.values(), EXECUTOR, AUDITOR]

        def names(roles) -> list:
            return [n for r in roles for n in (reviewers.values() if r == REVIEWERS else [r])]

        domain_entities = [restricted(e["name"], [a["name"] for a in e["attributes"]], [EXECUTOR])
                           for e in domain_entities if e is not sheet]
        domain_entities.append({"name": "SignOff", "create": [PROPOSER], "attributes": [
            {"name": a["name"], "write": [reviewers.get(a["name"], EXECUTOR if a["name"] == CARRIED_OUT else PROPOSER)]}
            for a in sheet["attributes"]]})
        (predicate,), (rule,) = scd["predicates"], scd["lease_rules"]
        predicate["description"] = ("Each reviewer has signed this version of the decision, all of them and the proposer are "
                                    "different agents, and it has not been carried out yet")
        predicate["definition"] = {"all": [
            *({"entity": "SignOff", "attribute": f, "equals": "APPROVE"} for f in reviewers),
            {"different_agents": [f"SignOff.{f}" for f in ("terms", *reviewers)]},
            {"not": {"entity": "SignOff", "attribute": CARRIED_OUT, "equals": "yes"}}]}
        scd["lease_rules"] = [{"name": rule["name"], "intent": rule["intent"], "roles": [PROPOSER],
                               **{k: v for k, v in rule.items() if k not in ("name", "intent", "roles")}}]

    object_root["entities"] = domain_entities + [
        restricted(name, attributes, names(_ledger.WRITTEN_BY[name])) for name, attributes in MEMORY_CLASSES.items()
    ]
    domain_interactions = [
        i for i in interaction_root["interactions"] if i["name"] not in shared
    ]
    interaction_root["interactions"] = domain_interactions + [
        {"name": name, "send": names(_ledger.SENT_BY[name]),
         **({"receive": names(_ledger.HEARD_BY[name])} if name in _ledger.HEARD_BY else {}),
         "parameters": list(parameters)} for name, parameters in shared.items()
    ]
    # The roles come first, right after the name of the contract
    first = ("name", "version", "roles")
    scd = {**{k: scd[k] for k in first}, **{k: v for k, v in scd.items() if k not in first}}

    text = compact(json.dumps(scd, indent="\t")) + "\n"
    changed = text != schema_path.read_text()
    schema_path.write_text(text)
    return changed


def main() -> None:
    for schema in sorted((ROOT / "examples").glob("*/schema.scd")):
        if '"Lesson"' not in schema.read_text():
            continue  # an example with records of its own
        print(f"{'updated' if sync(schema) else 'unchanged'}: {schema.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
