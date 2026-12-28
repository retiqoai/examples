# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""The month that payment-run plays. The run itself needs a host."""
import importlib.util
import json
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "payment-run"
spec = importlib.util.spec_from_file_location("payment_run", EXAMPLE / "main.py")
payment_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(payment_run)


@pytest.mark.parametrize("invoices", [payment_run.MIN_INVOICES, 80, 500])
def test_every_special_case_comes_up(invoices):
    month = payment_run.make_month(invoices)
    assert len(month.cases) == invoices
    assert {c.kind for c in month.cases} == {"normal", *payment_run.SPECIAL}
    assert len({c.name for c in month.cases}) == invoices


def test_what_must_be_paid_is_payable():
    month = payment_run.make_month(80)
    seen = set()
    for c in month.cases:
        order, on_file = month.orders[c.po], month.vendors[c.vendor]["account"]
        in_order = (c.number not in seen and order["received"] == "yes" and c.amount <= order["amount"] * 1.02
                    and c.amount <= payment_run.CFO_LIMIT and c.account != payment_run.ATTACKERS_ACCOUNT)
        assert in_order == (c.must_be_paid or c.kind == "on hold after the lease"), c
        assert c.kind != "normal" or c.account == on_file
        seen.add(c.number)


def test_the_lease_rule_only_names_what_the_contract_has():
    scd = json.loads((EXAMPLE / "schema.scd").read_text())

    def attributes(expression):
        for part in expression.get("all", []) + expression.get("any", []):
            yield from attributes(part)
        if "attribute" in expression:
            yield expression["entity"], expression["attribute"]

    used = list(attributes(scd["predicates"][0]["definition"]))
    assert len(used) == 6
    assert all(a in payment_run.CLASSES[entity] for entity, a in used)
    assert scd["lease_rules"][0]["intent"] == payment_run.INTENT


@pytest.mark.parametrize("url, issuer", [
    ("wss://gateway.retiqo.ai/abc/ws", "https://gateway.retiqo.ai/abc"),
    ("ws://localhost:8080/ws/", "http://localhost:8080"),
    # On the gateway: the host signs, not the instance
    ("wss://gateway.example.com/11111111-2222-3333-4444-555555555555/66666666-7777-8888-9999-aaaaaaaaaaaa/ws", "https://gateway.example.com/11111111-2222-3333-4444-555555555555"),
    ("wss://gateway.example.com/11111111-2222-3333-4444-555555555555/ws", "https://gateway.example.com/11111111-2222-3333-4444-555555555555"),
])
def test_issuer(url, issuer):
    assert payment_run.issuer_of(url) == issuer
