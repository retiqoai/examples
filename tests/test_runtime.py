# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""Several examples can run at once and share their agents: each agent is provisioned once."""
import asyncio
import json
import os
import time
from pathlib import Path

from common import runtime
from common.runtime import REPO_ROOT, ExecutionSession, Settings


def _session(folder: Path) -> ExecutionSession:
    settings = Settings(app_id="app", devices_file=folder / "devices.txt", credentials_file=folder / "credentials.json")
    return ExecutionSession(REPO_ROOT / "examples" / "treasury-approvals", "test", offline=False, settings=settings)


def test_an_agent_is_provisioned_once(tmp_path, monkeypatch):
    asked = []

    async def provision_device(host_url, app_id, token):
        asked.append(token)
        await asyncio.sleep(0.05)
        return f"address of {token}", b"key"

    class Connected(Exception):
        pass

    class Transport:
        def __init__(self, host_url, address, private_key):
            raise Connected(address)

    monkeypatch.setattr("retiqo.ws.provisioning.provision_device", provision_device)
    monkeypatch.setattr("retiqo.transport.WebSocketTransportProvider", Transport)
    (tmp_path / "devices.txt").write_text("a.1\nb.2\n")

    async def run():
        sessions = [_session(tmp_path) for _ in range(5)]
        return await asyncio.gather(*(s.connect(n) for s in sessions for n in ("x", "y")), return_exceptions=True)

    results = asyncio.run(run())
    assert all(isinstance(r, Connected) for r in results), results
    assert sorted(asked) == ["a.1", "b.2"]
    saved = tmp_path / "credentials.json"
    assert set(json.loads(saved.read_text())) == {"a.1", "b.2"}
    assert saved.stat().st_mode & 0o077 == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["credentials.json", "devices.txt"]


def test_the_lock_of_a_killed_example_does_not_last(tmp_path):
    left = tmp_path / "credentials.json.lock"
    left.touch()
    os.utime(left, (time.time() - 300,) * 2)

    async def run():
        async with runtime._lock(tmp_path / "credentials.json"):
            return left.exists()

    assert asyncio.run(asyncio.wait_for(run(), 5))
    assert not left.exists()


def test_a_relative_path_counts_from_the_repository_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RETIQO_DEVICES_FILE", ".retiqo/other.txt")
    monkeypatch.setenv("RETIQO_CREDENTIALS_FILE", str(tmp_path / "c.json"))
    assert Settings().devices_file == REPO_ROOT / ".retiqo" / "other.txt"
    assert Settings().credentials_file == tmp_path / "c.json"
