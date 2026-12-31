# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
The hosting side of the federated learning example, when the auditor comes from another company.

It opens the execution under a fixed name, waits for the invited auditor, makes the eight release
decisions and stays open until you press Enter. No agent of its own takes the role auditor.

    python with_auditor.py                                  # the execution is called model-releases
    python with_auditor.py --execution demo --wait-minutes 60
"""
import argparse
import asyncio
import sys
from pathlib import Path

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))
sys.path.insert(0, str(EXAMPLE_DIR))

from common.loop import Guest, run_with_guest  # noqa: E402
from main import SCENARIO  # noqa: E402


def parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Eight release decisions, audited by an invited company")
    parser.add_argument("--execution", default="model-releases", metavar="NAME",
                        help="name of the execution. The auditor's agent has to be set up with the same one (model-releases)")
    parser.add_argument("--wait-minutes", type=float, default=30, metavar="N", help="how long to wait for the auditor (30)")
    return parser.parse_args()


if __name__ == "__main__":
    options = parse()
    sys.stdout.reconfigure(line_buffering=True)
    try:
        result = asyncio.run(run_with_guest(SCENARIO, EXAMPLE_DIR, Guest(options.execution, "auditor", options.wait_minutes)))
        sys.exit(0 if result["ok"] else 1)
    except KeyboardInterrupt:
        sys.exit(130)
