# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Connect agents to a state channel execution, either on a RetiQo instance host or offline.

Online, every agent connects as its own agent (device) registered in your RetiQo
application and joins the execution over an authenticated WebSocket. Offline (`--offline`),
agents share an in-process LocalFederation so you can read and run the flow without a host.

Agent credentials (online only)
-------------------------------
The host only accepts agents that were provisioned in advance: each agent must first be
created in the portal, in your application, and given an enrollment token on its page there.
List the tokens, one per line, in `.retiqo/devices.txt` at the repository root. The first time
an agent slot is used, its device is provisioned: it generates its own key pair and registers
its address with the host. The address and private key are saved to `.retiqo/credentials.json`
(git-ignored) and reused on every later run, so each device is provisioned only once.
Agents take devices in the order they join, so the same pool serves every example, also when
several run at once: an agent can take part in several executions at the same time.
"""
import argparse
import asyncio
import contextlib
import inspect
import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

from retiqo import RTIInternalError, RTISurrogate
from retiqo.exceptions import ActorsCurrentlyJoined, StateChannelExecutionAlreadyExists, StateChannelExecutionDoesNotExist

from .actor import MemoryActor
from .local import LocalFederation
from .memory import InstitutionalMemory
from .rights import Rights


if "role" not in inspect.signature(RTISurrogate.join_state_channel_execution).parameters:
    raise SystemExit("The examples need version 0.6.0 or later of the RetiQo SDK. Run: pipenv install")

_UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LOST_AGENT_SECONDS = 180  # by then a host has given up on an agent whose connection broke


@dataclass
class Settings:
    host_url: str = field(default_factory=lambda: os.getenv("RETIQO_HOST_URL", "ws://localhost:8080/ws"))
    app_id: str = field(default_factory=lambda: os.getenv("RETIQO_APP_ID", ""))
    # A relative path counts from the repository root, wherever the example is started
    devices_file: Path = field(default_factory=lambda: (
        REPO_ROOT / os.getenv("RETIQO_DEVICES_FILE", ".retiqo/devices.txt")))
    credentials_file: Path = field(default_factory=lambda: (
        REPO_ROOT / os.getenv("RETIQO_CREDENTIALS_FILE", ".retiqo/credentials.json")))

    def contract_id(self, example: str) -> str:
        """The ID of the contract in the portal that has this example's schema.scd."""
        key = "RETIQO_CONTRACT_ID_" + example.upper().replace("-", "_")
        contract_id = os.getenv(key, "")
        if not contract_id:
            raise SystemExit(
                f"{key} is not set. Create a contract in the RetiQo portal, in your application, paste "
                f"examples/{example}/schema.scd as its State Channel Definition, and put the contract's ID in .env."
            )
        return contract_id


def parse_args(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--offline", action="store_true",
                        help="run against an in-process simulation instead of a RetiQo host")
    return parser.parse_args()


@dataclass
class Agent:
    name: str
    actor: MemoryActor
    rti: object
    memory: InstitutionalMemory
    transport: Optional[object] = None
    device_id: str = ""  # who this is, as the host knows it
    rights: Optional[Rights] = None  # what its role may do by the contract


class NotSetUp(Exception):
    """The portal has to be changed first. The text says how."""


class ExecutionSession:
    """Creates one execution and joins agents to it."""

    def __init__(self, example_dir: Path, execution_prefix: str, offline: bool,
                 settings: Optional[Settings] = None, first_slot: int = 0,
                 execution_name: str = "") -> None:
        """first_slot: where in devices.txt this execution's agents start, to run several at once.
        execution_name: a fixed name instead of one that is new each time. Other companies join by it."""
        self.example = example_dir.name
        self.schema_text = (example_dir / "schema.scd").read_text()
        self.execution_name = execution_name or f"{execution_prefix}-{uuid.uuid4().hex[:8]}"
        self.offline = offline
        self.settings = settings or Settings()
        self.guests = False  # whether agents of other companies may be in it
        self.agents: List[Agent] = []
        self._federation = LocalFederation() if offline else None
        self._created = False
        self._checked = False  # that the portal has the same contract as schema.scd
        self._next_slot = first_slot
        # Agents of the pool that are free again, because whoever used them has left
        self._free_slots: List[int] = []
        self._slot_of: Dict[str, int] = {}

    async def join(self, name: str, actor_type: str, role: str, twin_of: Optional[Agent] = None) -> Agent:
        """Connect a new agent, joining (and on first use creating) the execution in this role of the contract.

        twin_of: use the same agent of the pool a second time, in another role. It is not one of the session's agents."""
        actor = MemoryActor(name)
        transport = None
        if self.offline:
            rti, public_key = self.connect_offline(twin_of.device_id if twin_of else None), b""
        else:
            rti, transport, public_key = await self.connect(name, self.slot_of(twin_of.name) if twin_of else None)

        await self.create(rti)

        try:
            await self.join_as(rti, role, actor_type, public_key, actor)
        except BaseException:
            if transport is not None:
                await close_online(Agent(name, actor, rti, None, transport))
            raise
        rights = Rights(self.schema_text, role)
        memory = InstitutionalMemory(rti, name, rights=rights)
        actor.attach(memory)
        await memory.connect()
        agent = Agent(name, actor, rti, memory, transport, json.loads(await rti.get_self())["device_id"], rights)
        if twin_of is None:
            self.agents.append(agent)
        return agent

    async def create(self, rti) -> None:
        """Create the execution over this connection, unless that was done already."""
        if self._created:
            return
        try:
            await rti.create_state_channel_execution(
                self.execution_name, self.schema_text if self.offline else self.settings.contract_id(self.example))
        except StateChannelExecutionAlreadyExists:
            raise NotSetUp(
                f"{self.execution_name} is open already. If it is from an earlier run, wait a minute until that has closed "
                "it, or end it on the portal's Overview page.") from None
        self._created = True

    def slot_of(self, name: str) -> int:
        """Which agent of the pool this one is."""
        return self._slot_of[name]

    async def join_as(self, rti, role: str, actor_type: str, public_key: bytes, actor) -> None:
        """Join the execution in one of the agent's roles. Says what to do if the portal is not set up for that."""
        try:
            await rti.join_state_channel_execution(actor_type, self.execution_name, public_key, actor, role=role)
        except RTIInternalError as exc:
            if "does not have the role" in str(exc) or "needs an update" in str(exc):
                raise NotSetUp(
                    f"{exc}\nIn the portal, open the contract of {self.example}, choose \"Give roles to agents\", then all "
                    "roles and all agents. Roles count from the next time an agent joins.") from None
            raise
        if not self.offline and not self._checked:
            running = json.loads(await rti.get_contract())
            if json.loads(running["scd"]) != json.loads(self.schema_text):
                raise NotSetUp(
                    f"The contract {running['name']} {running['version']} in the portal is not examples/{self.example}/schema.scd. "
                    "Open it in the portal, choose Edit and Raw JSON, and paste the file again.")
            self._checked = True

    async def leave(self, agent: Agent) -> None:
        """Resign one agent. Records other agents already hold stay in their ledgers."""
        await resign(agent)
        if agent.transport is not None:
            await close_online(agent)
            self._free_slots.append(self._slot_of.pop(agent.name))
        self.agents.remove(agent)

    async def dismiss(self, twin: Agent) -> None:
        """Resign an agent that joined as somebody's twin."""
        await resign(twin)
        if twin.transport is not None:
            await close_online(twin)

    def crash(self, agent: Agent) -> None:
        """Cut an agent off without a goodbye, as when its process is killed. The host gives up on
        the connection after two minutes."""
        self.agents.remove(agent)
        if agent.transport is None:
            self._federation.lose(agent.rti)
            return
        if agent.transport._recv_task:
            agent.transport._recv_task.cancel()
        agent.transport._websocket.transport.abort()

    async def settle(self) -> None:
        """Offline: let the simulation notice who crashed. A host does that by itself."""
        if self.offline:
            await self._federation.settle()

    async def close(self) -> None:
        """Resign every agent, destroy the execution, then disconnect."""
        remaining = list(self.agents)
        for agent in remaining:
            await resign(agent)
        gone = not self._created
        if self._created and self.offline:
            gone = await self._destroy(self._federation.connect())
        for agent in remaining:
            if agent.transport is not None:
                gone = gone or await self._destroy(agent.rti)
                await close_online(agent)
                self._free_slots.append(self._slot_of.pop(agent.name))
        self.agents.clear()
        if not gone and not self.offline:
            # Every connection broke. The host keeps the execution until somebody destroys it.
            try:
                rti, transport, _ = await self.connect("cleanup")
                gone = await self._destroy(rti)
                await close_online(Agent("cleanup", None, rti, None, transport))
            except (Exception, SystemExit) as exc:
                print(f"could not connect again to clean up: {exc}")
            if not gone:
                print(f"{self.execution_name} is still on the host. You can end it on the portal's Overview page.")

    async def _destroy(self, rti) -> bool:
        """Destroy the execution over this connection. False if that doesn't work.

        The host refuses while agents are in it, and it counts one whose connection broke for two more minutes."""
        deadline = time.monotonic() + LOST_AGENT_SECONDS
        waiting = False
        while True:
            try:
                await rti.destroy_state_channel_execution(self.execution_name)
                return True
            except StateChannelExecutionDoesNotExist:
                return True
            except ActorsCurrentlyJoined as exc:
                if self.offline or time.monotonic() > deadline:
                    print(f"destroy failed: {exc}")
                    return False
                if not waiting:
                    print("Waiting for the invited agents to leave. They do that by themselves, once nobody of your company "
                          "is there ..." if self.guests else
                          "Waiting for the host to give up on agents that lost their connection, up to "
                          f"{LOST_AGENT_SECONDS // 60} minutes, to clean up.")
                waiting = True
                await asyncio.sleep(5)
            except Exception as exc:
                print(f"destroy failed: {exc}")
                return False

    def connect_offline(self, device_id: Optional[str] = None, company: str = ""):
        """Connect an agent to the simulation. Returns its RTI."""
        return self._federation.connect(device_id, company)

    async def connect(self, name: str, slot: Optional[int] = None):
        """Connect the next agent of the pool to the host, or the one in this slot. Returns its RTI, its transport and its
        public key."""
        from retiqo import RTI
        from retiqo.crypto.ec_key import ECKey
        from retiqo.transport import WebSocketTransportProvider

        if not self.settings.app_id:
            raise SystemExit(
                "RETIQO_APP_ID is not set. Create an application in the RetiQo portal, put its ID "
                "in .env (see .env.example and the README), or run with --offline."
            )
        device_id = self._device_for_next_slot(name, slot)
        agent_id = device_id.split(".")[0]  # an enrollment token is <agent id>.<secret>: never print it whole
        saved = _load_json(self.settings.credentials_file).get(device_id)
        if saved is None:
            # Another example may be running and want the same agent
            async with _lock(self.settings.credentials_file):
                saved = _load_json(self.settings.credentials_file).get(device_id)
                if saved is None:
                    saved = await self._provision(name, device_id, agent_id)
        address, private_key = saved["address"], bytes.fromhex(saved["private_key"])

        transport = WebSocketTransportProvider(self.settings.host_url, address, private_key)
        await transport.connect()
        rti = await RTI.create_rti_surrogate_async(transport)
        if rti is None:
            raise RuntimeError(f"could not connect {name} to {self.settings.host_url}")
        public_key = ECKey.from_private(private_key).get_public_key_bytes(compressed=False)
        if public_key[:1] == b"\x04":
            public_key = public_key[1:]
        return rti, transport, public_key

    async def _provision(self, name: str, device_id: str, agent_id: str) -> Dict[str, str]:
        """Let an agent make its key pair and register with the host, and keep the result."""
        from retiqo.ws.provisioning import provision_device

        print(f"[{name}] provisioning agent {agent_id} (first use)")
        try:
            address, private_key = await provision_device(self.settings.host_url, self.settings.app_id, device_id)
        except Exception as exc:
            raise SystemExit(
                f"Provisioning agent {agent_id} failed: {exc}\n"
                f"The host only accepts agents created in advance. Check that {self.settings.devices_file} has the "
                "agent's enrollment token from the portal (it works once, within 7 days), that the agent is in "
                f"application {self.settings.app_id}, and that the application is deployed to the host at "
                f"{self.settings.host_url}. An agent that is already Active can only be used with the "
                "credentials saved when it was first provisioned."
            ) from exc
        credentials = _load_json(self.settings.credentials_file)
        credentials[device_id] = {"address": address, "private_key": private_key.hex()}
        _save_json(self.settings.credentials_file, credentials)
        return credentials[device_id]

    def _device_for_next_slot(self, name: str, again: Optional[int] = None) -> str:
        path = self.settings.devices_file
        pool = []
        if path.exists():
            pool = [line.strip() for line in path.read_text().splitlines()
                    if line.strip() and not line.strip().startswith("#")]
        if again is not None:
            return pool[again]
        slot = self._free_slots.pop() if self._free_slots else self._next_slot
        if slot >= len(pool):
            raise SystemExit(
                f"{name} needs agent #{slot + 1}, but {path} lists {len(pool)} agent(s). "
                "Create more agents in the RetiQo portal (in your application) and add "
                "their enrollment tokens to that file, one per line. See 'Running against a RetiQo host' in the README."
            )
        self._next_slot = max(self._next_slot, slot + 1)
        self._slot_of[name] = slot
        return pool[slot]


def issuer_of(host_url: str) -> str:
    """The address a host signs its leases with, from an instance's WebSocket URL.

    On the gateway that is https://<gateway>/<host id>: the URL without the instance and the /ws."""
    url = host_url.replace("wss://", "https://", 1).replace("ws://", "http://", 1).rstrip("/")
    url = url[:-3] if url.endswith("/ws") else url
    return re.sub(rf"(/{_UUID})/{_UUID}$", r"\1", url)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _save_json(path: Path, data: dict) -> None:
    """Replace the file as a whole, so that another example never reads half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.{os.getpid()}")
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:  # readable by you only
        json.dump(data, file, indent=2)
    os.replace(new, path)


@contextlib.asynccontextmanager
async def _lock(path: Path, timeout: float = 120.0):
    """One process and one agent at a time. The lock is a file: what a killed example left behind counts
    for no more than two minutes."""
    lock = path.with_name(path.name + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > timeout:
                    lock.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
            await asyncio.sleep(0.1)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


async def resign(agent: Agent) -> None:
    """Resign, releasing attributes if the agent still owns any.
    Resign actions: 4 = NO_ACTION, 1 = RELEASE_ATTRIBUTES, 3 = DELETE_OBJECTS_AND_RELEASE_ATTRIBUTES."""
    last_error = None
    for action in (4, 1, 3):
        try:
            await agent.rti.resign_state_channel_execution(action)
            return
        except Exception as exc:
            text = f"{type(exc).__name__} {exc}".lower()
            if "notexecutionmember" in text.replace(" ", "") or "not execution member" in text:
                return
            last_error = exc
    print(f"[{agent.name}] resign failed: {last_error}")


async def close_online(agent: Agent) -> None:
    from retiqo import RTI
    try:
        RTI.destroy_rti_surrogate(agent.rti)
    except Exception:
        pass
    try:
        await agent.transport.disconnect()
    except Exception:
        pass


def main(run, description: str) -> None:
    """Run an example from the command line. Exits with 0 if all its checks passed."""
    offline = parse_args(description).offline
    sys.stdout.reconfigure(line_buffering=True)  # so that a log file can be followed with tail -f
    try:
        sys.exit(0 if asyncio.run(run(offline))["ok"] else 1)
    except KeyboardInterrupt:
        sys.exit(130)


def banner(title: str) -> None:
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)
