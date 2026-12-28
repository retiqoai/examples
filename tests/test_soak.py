# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""The soak test itself, without a host: it repeats, ends in time, and does not hide a failure."""
import os
import subprocess
import sys
from pathlib import Path

SOAK = Path(__file__).resolve().parent.parent / "tools" / "soak.py"


def soak(tmp_path, *options, **env):
    return subprocess.run([sys.executable, str(SOAK), "--logs", str(tmp_path), *options], env={**os.environ, **env},
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)


def test_repeats_the_examples_and_passes(tmp_path):
    result = soak(tmp_path, "--offline", "--minutes", "0.1", "--only", "treasury-approvals")
    assert result.returncode == 0, result.stdout
    assert "PASSED: nothing failed" in result.stdout
    assert result.stdout.count("ok    treasury-approvals") > 1
    assert "compared 1 times" in result.stdout


def test_a_failed_run_fails_the_test(tmp_path):
    result = soak(tmp_path, "--minutes", "0.05", "--only", "payment-run", "--no-open-execution",
                  RETIQO_APP_ID="", RETIQO_CONTRACT_ID_PAYMENT_RUN="none")
    assert result.returncode == 1, result.stdout
    assert "FAILED: " in result.stdout and "RETIQO_APP_ID is not set" in result.stdout
