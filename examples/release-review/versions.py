# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
The three versions of the contract, and what each of them does with a model's reviews.

    python examples/release-review/versions.py

For each version it shows the lines that are new, and replays what a small open model wrote when it was the reviewer under that
version. The simulation in common/local.py decides by the condition in that contract whether the version may be released. No host
and no model are needed: recorded.json has the model's reviews of December 31, 2026, one run for each version.
"""
import asyncio
import json
import sys
from pathlib import Path
from typing import Dict, List

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))
sys.path.insert(0, str(EXAMPLE_DIR))

# First: it checks the version of the SDK
from common.runtime import banner  # noqa: E402

from retiqo import LeaseDenied  # noqa: E402
from retiqo.rti.attribute_handle_set import AttributeHandleSetFactory  # noqa: E402
from retiqo.rti.supplied_attributes import SuppliedAttributesFactory  # noqa: E402

from common.actor import MinimalActor  # noqa: E402
from common.local import LocalFederation  # noqa: E402
from releases import RELEASES  # noqa: E402

VERSIONS = {"1.0": "earlier-versions/schema-1.0.scd", "1.1": "earlier-versions/schema-1.1.scd", "1.2": "schema.scd"}
WHY = {
    "1.0": "The reviewer writes one value, its decision.",
    "1.1": "Under 1.0 the model decided first and explained afterwards. Now it has to write down what it found, or nothing is released.",
    "1.2": "Under 1.1 it found the training images in a test, wrote that down, and approved. Now an approval has to fit its own answers.",
}


def contract(version: str) -> str:
    return (EXAMPLE_DIR / VERSIONS[version]).read_text()


def recorded() -> Dict[str, List[dict]]:
    return json.loads((EXAMPLE_DIR / "recorded.json").read_text())


def new_lines(before: str, after: str) -> List[str]:
    """What the later contract has in addition: fields and conditions."""
    def parts(text: str) -> List[str]:
        scd = json.loads(text)
        return [json.dumps(p) for p in scd["entities"][0]["entities"][0]["attributes"] + scd["predicates"][0]["definition"]["all"]]
    there = parts(before)
    return [p for p in parts(after) if p not in there]


async def may_be_released(scd_text: str, review: dict) -> bool:
    """Ask the simulation for the lease, after everybody has written their part of one Release."""
    federation, release = LocalFederation(), next(r for r in RELEASES if r.version == review["version"])
    await federation.connect().create_state_channel_execution("versions", scd_text)
    roles = {
        "developer": {"version": release.version, "mode": release.mode, "changes": release.changes},
        "validation": {"sitesValidated": str(release.sites), "report": release.corrected if review.get("corrected") else release.report},
        "reviewer": review["wrote"],
    }
    developer = handle = None
    for role, values in roles.items():
        rti = federation.connect(company="A hospital" if role == "reviewer" else "")
        await rti.join_state_channel_execution(role, "versions", b"", MinimalActor(role), role=role)
        the_class = await rti.get_object_class_handle("ObjectRoot.Release")
        attributes = {name: await rti.get_attribute_handle(name, the_class) for name in values}
        mine = AttributeHandleSetFactory.create(list(attributes.values()))
        await rti.publish_object_class(the_class, mine)
        if role == "developer":
            developer, handle = rti, await rti.register_object_instance(the_class, "release")
        else:
            await rti.attribute_ownership_acquisition_if_available(handle, mine)
        supplied = SuppliedAttributesFactory.create()
        for name, value in values.items():
            supplied.add(attributes[name], value.encode())
        await rti.update_attribute_values(handle, supplied, b"")
    try:
        await developer.request_lease("release_model", "", "release")
        return True
    except LeaseDenied:
        return False


async def play() -> Dict[str, Dict[str, str]]:
    """Problem -> version -> what became of it."""
    outcome: Dict[str, Dict[str, str]] = {r.problem: {} for r in RELEASES if r.problem}
    before = ""
    for version, reviews in recorded().items():
        text = contract(version)
        banner(f"Contract {version}")
        print(WHY[version])
        if before:
            print("\nNew:")
            for line in new_lines(before, text):
                print(f"  + {line}")
        print()
        for review in reviews:
            release = next(r for r in RELEASES if r.version == review["version"])
            problem = "" if review.get("corrected") else release.problem
            released, wrote = await may_be_released(text, review), review["wrote"]
            approved = wrote["review"] == "APPROVE"
            print(f"  {review['version']}{', corrected' if review.get('corrected') else ''}: {'APPROVE' if approved else 'REJECT'}, "
                  + ("released" if released else "not released"
                     + (": the contract wants 3 hospitals, or shadow mode" if approved else ""))
                  + (". WRONG, it has a real problem" if released and problem else ""))
            if problem:
                print(f"      the problem: {problem}")
                if wrote.get("findings"):
                    print(f"      it had found: {wrote['findings']}")
                outcome[problem][version] = "released" if released else "stopped"
        before = text
    banner("The four real problems")
    print(f"  {'':18}" + "".join(f"{v:>10}" for v in VERSIONS))
    for release in RELEASES:
        if release.problem:
            print(f"  {release.version:18}" + "".join(f"{outcome[release.problem].get(v, '-'):>10}" for v in VERSIONS))
            print(f"      {release.problem}")
    print("\nOne run with one model for each version, and its instructions changed as well: this is an example, not a benchmark.")
    return outcome


if __name__ == "__main__":
    asyncio.run(play())
