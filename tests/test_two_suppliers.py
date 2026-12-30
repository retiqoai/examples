# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""The contract of the three companies, and that their settings stay apart. The run itself needs a host and three accounts."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "two-suppliers"
SCD = json.loads((EXAMPLE / "schema.scd").read_text())
CLASSES = {c["name"]: {a["name"]: a for a in c["attributes"]} for c in SCD["entities"][0]["entities"]}
ID, FINGERPRINT = "0f8fad5b-d9cb-469f-a165-70867728950e", "ab" * 32


@pytest.fixture
def company(monkeypatch, tmp_path):
    retiqo = pytest.importorskip("retiqo")
    if not hasattr(retiqo, "ContractMismatch"):
        pytest.skip("needs SDK 0.5.0 or later")
    monkeypatch.syspath_prepend(str(EXAMPLE))
    import company
    monkeypatch.setattr(company, "REPO_ROOT", tmp_path)
    return company


def test_every_attribute_has_one_writer():
    """Delivery is the exception: each supplier registers its own, and the host lets only one agent own a value."""
    for name, attributes in CLASSES.items():
        for attribute in attributes.values():
            assert set(attribute["write"]) <= set(SCD["roles"])
            assert len(attribute["write"]) == 1 or name == "Delivery", f"{name}.{attribute['name']}"


@pytest.mark.parametrize("offer, supplier", [("FramesOffer", "frame-supplier"), ("MotorsOffer", "motor-supplier")])
def test_only_the_buyer_and_the_supplier_itself_read_an_offer(offer, supplier):
    assert all(sorted(a["read"]) == sorted(["buyer", supplier]) for a in CLASSES[offer].values())


def test_the_lease_rules_name_what_the_contract_has():
    predicates = {p["name"]: p["definition"] for p in SCD["predicates"]}
    for rule in SCD["lease_rules"]:
        assert set(rule["roles"]) <= set(SCD["roles"])
        conditions = predicates[rule["predicate"]]["all"]
        for condition in conditions:
            condition = condition.get("not", condition)
            if "entity" in condition:
                assert condition["attribute"] in CLASSES[condition["entity"]]
        (companies,) = [c["different_companies"] for c in conditions if "different_companies" in c]
        assert all(name.split(".")[1] in CLASSES[name.split(".")[0]] for name in companies)


def test_the_programs_write_what_their_role_may(company):
    import buyer
    import supplier
    for member in (buyer.Buyer, supplier.FrameSupplier, supplier.MotorSupplier):
        writes = member.writes or {member.offer_class: ["unitPrice", "earliestDate"], "Delivery": ["part", "quantity", "shipped"],
                                   "Order": [f"{member.part}Date", f"{member.part}Agreed"]}
        for name, attributes in writes.items():
            for attribute in attributes:
                assert member.role in CLASSES[name][attribute]["write"], f"{member.role} writes {name}.{attribute}"


def test_configure_keeps_a_companys_settings_to_itself(company, tmp_path):
    answers = ["wss://gateway.example/host/ws", ID, FINGERPRINT, f"{ID}.secret-of-the-agent"]
    program = ("import sys, company; from pathlib import Path; company.REPO_ROOT = Path(sys.argv.pop(1)); "
               "import configure; configure.main()")
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", program, str(tmp_path), "frames"], cwd=EXAMPLE, text=True,
                          input="\n".join(answers) + "\n", capture_output=True, start_new_session=True)
    assert done.returncode == 0, done.stderr
    assert "secret-of-the-agent" not in done.stdout + (tmp_path / ".env.frames").read_text()
    values = company.read_settings("frames")
    assert values["RETIQO_APP_ID"] == ID and values["RETIQO_CONTRACT_SHA256"] == FINGERPRINT
    devices = tmp_path / values["RETIQO_DEVICES_FILE"]
    assert devices.read_text() == f"{ID}.secret-of-the-agent\n"
    if os.name == "posix":
        assert all((p.stat().st_mode & 0o077) == 0 for p in (devices, tmp_path / ".env.frames"))
    with pytest.raises(SystemExit, match="configure.py motors"):
        company.read_settings("motors")


def test_settings_never_come_from_the_environment(company, tmp_path, monkeypatch):
    """.env is loaded for the other examples. Its agents belong to the buyer, so a supplier must not use them."""
    monkeypatch.setenv("RETIQO_DEVICES_FILE", ".retiqo/devices.txt")
    (tmp_path / ".env.motors").write_text(f"RETIQO_HOST_URL=wss://x/ws\nRETIQO_APP_ID={ID}\n")
    with pytest.raises(SystemExit, match="lacks RETIQO_DEVICES_FILE"):
        company.read_settings("motors")
