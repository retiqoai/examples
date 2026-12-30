# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Soak test: keep a RetiQo host busy for an hour (or any other time) and check that it stays correct.

Two things happen at once, for the whole time:

- The examples run again and again, two at a time. Each run is a new execution in which agents join,
  sign, get leases, crash, are replaced and leave, and each run checks itself.
- One execution stays open. A writer changes its records a few times a second, two readers follow, and
  their connections must last. Every minute the readers must hold exactly what was written. Every ten
  minutes a newcomer joins, catches up and leaves.

    python tools/soak.py                                  # one hour against the host in .env
    python tools/soak.py --minutes 10                     # a short one first
    python tools/soak.py --only payment-run --parallel 1
    python tools/soak.py --offline --minutes 1            # try the script itself, without a host

It starts nothing that would not finish in time, so it ends by itself, with every execution closed.
Press Ctrl-C once to end early in the same way, twice to stop at once. The output and the log of every
run go to soak/<date>/. Exits with 0 if nothing failed.
"""
import argparse
import asyncio
import collections
import importlib.metadata
import os
import re
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(EXAMPLES))

from common import ExecutionSession  # noqa: E402  (also loads .env)

ALL = ["payment-run", "treasury-approvals", "options-hedging", "enterprise-multi-agent",
       "supply-chain-coordination", "ai-agent-marketplace", "federated-learning", "performance-test"]
NO_OFFLINE_MODE = {"payment-run"}
NEEDS_SDK = (0, 6, 0)
RUN_TIMEOUT = 15 * 60       # an example that takes longer hangs
FAILURES_IN_A_ROW = 5       # then something is wrong for good, and going on would only repeat it
PAUSE_AFTER_FAILURE = 10

RECORDS = 20
READERS = 2
CHECK_EVERY = 60
NEWCOMER_EVERY = 600
REPORT_EVERY = 300
ANSWER_TIMEOUT = 60


class Soak:
    def __init__(self, args) -> None:
        self.args = args
        self.start = time.monotonic()
        self.end = self.start + args.minutes * 60
        self.stopping = False
        self.folder = ROOT / args.logs / time.strftime("%Y-%m-%d-%H%M%S")
        self.folder.mkdir(parents=True)
        self.output = open(self.folder / "soak.log", "w", buffering=1)
        self.running = {}                                 # process -> example
        self.runs = collections.defaultdict(list)         # example -> [(passed, seconds)]
        self.checks_passed = self.checks_skipped = 0
        self.failures = []                                # (time, what, why)
        self.failed_in_a_row = 0
        # The open execution
        self.latencies = []  # (seconds since the start, milliseconds), one for each reader and change
        self.changes = self.comparisons = self.newcomers = self.connections = 0

    def say(self, text: str = "") -> None:
        print(text, flush=True)
        self.output.write(text + "\n")

    def note(self, text: str) -> None:
        self.say(f"{time.strftime('%H:%M:%S')}  {text}")

    def failed(self, what: str, why: str) -> None:
        self.failures.append((time.strftime("%H:%M:%S"), what, why))
        self.note(f"FAIL  {what}: {why}")

    @staticmethod
    def _shown(path: Path) -> str:
        return str(path.relative_to(ROOT) if ROOT in path.parents else path)

    @property
    def left(self) -> float:
        return 0 if self.stopping else self.end - time.monotonic()

    async def sleep(self, seconds: float) -> None:
        """Sleep, but no longer than the test lasts."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and self.left > 0:
            await asyncio.sleep(min(0.5, max(0, until - time.monotonic())))

    def interrupt(self) -> None:
        if not self.stopping:
            self.stopping = True
            self.note(f"Stopping. {len(self.running)} example(s) still finish. Ctrl-C again stops them at once.")
            return
        for process in self.running:
            process.send_signal(signal.SIGINT)

    # ----- the examples, again and again -------------------------------------

    async def examples(self, names) -> None:
        turn = iter(int, 1)  # endless
        queue = (name for _ in turn for name in names)
        numbers = iter(range(1, sys.maxsize))

        async def worker():
            while self.left > 0:
                # The next one in turn that still fits
                name = next((n for n in (next(queue) for _ in names) if self._fits(n)), None)
                if name is None:
                    return
                if not await self._run(next(numbers), name):
                    await self.sleep(PAUSE_AFTER_FAILURE)

        await asyncio.gather(*(worker() for _ in range(self.args.parallel)))

    def _fits(self, name: str) -> bool:
        longest = max((seconds for ok, seconds in self.runs[name] if ok), default=0)
        return longest * 1.1 < self.left

    async def _run(self, number: int, name: str) -> bool:
        path = self.folder / f"{number:03d}-{name}.log"
        command = [sys.executable, str(EXAMPLES / name / "main.py")] + (["--offline"] if self.args.offline else [])
        began = time.monotonic()
        with open(path, "wb") as log:
            # In a session of its own, so that Ctrl-C reaches it only through interrupt()
            process = await asyncio.create_subprocess_exec(*command, stdout=log, stderr=log, cwd=ROOT,
                                                           env={**os.environ, "DEBUG": "1"}, start_new_session=True)
            self.running[process] = name
            try:
                await asyncio.wait_for(process.wait(), RUN_TIMEOUT)
                hung = False
            except asyncio.TimeoutError:
                hung = True
                process.send_signal(signal.SIGINT)
                try:
                    await asyncio.wait_for(process.wait(), 30)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
            finally:
                del self.running[process]
        seconds = time.monotonic() - began
        if self.stopping and process.returncode in (130, -signal.SIGINT):
            self.note(f"{name} was cut short")
            return True

        text = path.read_text(errors="replace")
        passed, skipped = (len(re.findall(rf"^  {word}  ", text, re.M)) for word in ("PASS", "SKIP"))
        self.checks_passed += passed
        self.checks_skipped += skipped
        ok = process.returncode == 0 and not hung
        self.runs[name].append((ok, seconds))
        if ok:
            self.failed_in_a_row = 0
            self.note(f"ok    {name}: {passed} checks, {seconds:.0f} s" + (f", {skipped} skipped" if skipped else ""))
            return True
        if hung:
            why = f"no end after {RUN_TIMEOUT // 60} minutes"
        else:
            lines = re.findall(r"^  FAIL  (.*(?:\n {8}.*)?)", text, re.M) or text.strip().splitlines()[-1:] or ["no output"]
            why = "; ".join(re.sub(r"\s+", " ", line) for line in lines)
        self.failed(name, f"{why} (see {self._shown(path)})")
        self.failed_in_a_row += 1
        if self.failed_in_a_row >= FAILURES_IN_A_ROW and not self.stopping:
            self.stopping = True
            self.note(f"{FAILURES_IN_A_ROW} runs failed in a row. Stopping early.")
        return False

    # ----- one execution that stays open --------------------------------------

    async def open_execution(self) -> None:
        while self.left > 0:
            try:
                self.connections += 1
                await self._stay_open()
            except Exception as exc:
                self.failed("open execution", f"{type(exc).__name__}: {exc}")
                await self.sleep(PAUSE_AFTER_FAILURE)

    async def _stay_open(self) -> None:
        # It borrows the contract of the performance test
        session = ExecutionSession(EXAMPLES / "performance-test", "soak", self.args.offline)
        began = {}  # (record, version) -> [when, readers still waiting for it]

        def watch(reader):
            ingest = reader.memory.ledger.ingest

            def timed(kind, values):
                key = (values.get("decisionId"), values.get("version"))
                if kind == "Decision" and key in began:
                    entry = began[key]
                    now = time.monotonic()
                    self.latencies.append((now - self.start, (now - entry[0]) * 1000))
                    entry[1] -= 1
                    if not entry[1]:
                        del began[key]
                ingest(kind, values)
            reader.memory.ledger.ingest = timed

        async def join(name, actor_type, role="reader"):
            agent = await session.join(name, actor_type, role)
            agent.memory.log = lambda *_: None
            return agent

        async def up_to_date(agent, what) -> None:
            deadline = time.monotonic() + ANSWER_TIMEOUT
            while not agent.memory.ledger.same_as(writer.memory.ledger):
                if time.monotonic() > deadline:
                    raise RuntimeError(f"{what} does not hold what was written after {ANSWER_TIMEOUT} s")
                await asyncio.sleep(0.05)

        try:
            writer = await join("soak-writer", "SoakWriter", "writer")
            readers = [await join(f"soak-reader-{i}", f"SoakReader{i}") for i in range(1, READERS + 1)]
            for reader in readers:
                watch(reader)
            self.note(f"open  {session.execution_name}: watch it on the portal's Overview page")
            names = [f"SOAK-{i:03d}" for i in range(RECORDS)]
            for name in names:
                await writer.memory.propose(name, "soak-test", name, proposal="v1", rationale="soak test")

            now = time.monotonic()
            next_change, next_check, next_newcomer = now, now + CHECK_EVERY, now + NEWCOMER_EVERY
            while self.left > 0:
                name = names[self.changes % RECORDS]
                version = writer.memory.ledger.decisions[name].version + 1
                began[name, str(version)] = [time.monotonic(), READERS]
                await writer.memory.revise(name, f"v{version}", "soak test")
                self.changes += 1

                now = time.monotonic()
                if now >= next_check:
                    for reader in readers:
                        await up_to_date(reader, reader.name)
                    self.comparisons += 1
                    next_check = now + CHECK_EVERY
                if now >= next_newcomer:
                    self.newcomers += 1
                    newcomer = await join(f"soak-newcomer-{self.newcomers}", f"SoakNewcomer{self.newcomers}")
                    await up_to_date(newcomer, "a newcomer")
                    await session.leave(newcomer)
                    next_newcomer = now + NEWCOMER_EVERY
                # A steady pace. After a pause it goes on from now and doesn't rush to catch up.
                next_change = max(next_change + 1 / self.args.rate, time.monotonic() - 1)
                await asyncio.sleep(max(0, next_change - time.monotonic()))
            for reader in readers:
                await up_to_date(reader, reader.name)
            self.comparisons += 1
        finally:
            await asyncio.wait_for(session.close(), 5 * ANSWER_TIMEOUT)

    # ----- reports ------------------------------------------------------------

    def _latency(self, since: float, until: float) -> str:
        values = sorted(ms for at, ms in self.latencies if since <= at < until)
        if not values:
            return "nothing arrived"
        return f"{statistics.median(values):.0f} ms median, {values[int(len(values) * 0.95)]:.0f} ms p95"

    async def report_progress(self) -> None:
        while True:
            await asyncio.sleep(REPORT_EVERY)
            now = time.monotonic() - self.start
            runs = sum(len(r) for r in self.runs.values())
            self.note(f"----  {now / 60:.0f} of {self.args.minutes:g} minutes: {runs} runs, {len(self.failures)} failures. "
                      + ("" if self.args.no_open_execution else
                         f"Open execution: {self.changes:,} changes, {self._latency(now - REPORT_EVERY, now)}"))

    def summary(self) -> bool:
        lasted = time.monotonic() - self.start
        self.say()
        self.say("=" * 72)
        self.say(f"Soak test: {lasted / 60:.1f} minutes")
        self.say("=" * 72)
        self.say(f"  {'example':<28}{'runs':>6}{'failed':>8}{'first':>9}{'last':>9}{'slowest':>10}")
        for name, runs in self.runs.items():
            if runs:
                times = [seconds for _, seconds in runs]
                self.say(f"  {name:<28}{len(runs):>6}{sum(1 for ok, _ in runs if not ok):>8}"
                         f"{times[0]:>7.0f} s{times[-1]:>7.0f} s{max(times):>8.0f} s")
        self.say(f"  {self.checks_passed:,} checks passed" + (f", {self.checks_skipped} skipped" if self.checks_skipped else ""))
        if not self.args.no_open_execution:
            self.say()
            self.say(f"  Open execution: {self.changes:,} changes over {self.connections} connection(s) of each agent, "
                     f"compared {self.comparisons} times, {self.newcomers} newcomers")
            parts = max(1, min(6, int(lasted / 60)))
            self.say("  From a change until a reader has it:")
            for i in range(parts):
                since, until = lasted * i / parts, lasted * (i + 1) / parts
                self.say(f"    minute {since / 60:>4.0f} to {until / 60:<4.0f} {self._latency(since, until)}")
        self.say()
        for at, what, why in self.failures:
            self.say(f"  FAIL  {at}  {what}: {why}")
        ok = any(self.runs.values()) and not self.failures
        result = (f"FAILED: {len(self.failures)} failure(s)" if self.failures else
                  "PASSED: nothing failed" if ok else "Nothing was tested: no example got to its end")
        self.say(f"  {result}. "
                 f"Logs: {self._shown(self.folder)}/")
        return ok

    async def run(self, names) -> bool:
        loop = asyncio.get_running_loop()
        # When a connection breaks, the SDK's background tasks end with an error too. It belongs in the log only.
        loop.set_exception_handler(lambda _, context: self.output.write(
            f"{time.strftime('%H:%M:%S')}  (background: {context.get('exception') or context['message']})\n"))
        for number in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(number, self.interrupt)
            except NotImplementedError:  # Windows
                pass
        self.note(f"{self.args.minutes:g} minutes, {self.args.parallel} example(s) at a time: {', '.join(names)}")
        progress = asyncio.ensure_future(self.report_progress())
        work = [self.examples(names)] + ([] if self.args.no_open_execution else [self.open_execution()])
        await asyncio.gather(*work)
        progress.cancel()
        return self.summary()


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--minutes", type=float, default=60)
    parser.add_argument("--parallel", type=int, default=2, help="examples at a time (default 2)")
    parser.add_argument("--rate", type=float, default=5, help="changes a second in the open execution (default 5)")
    parser.add_argument("--only", nargs="+", choices=ALL, metavar="EXAMPLE", help="these examples instead of all")
    parser.add_argument("--no-open-execution", action="store_true", help="only repeat the examples")
    parser.add_argument("--logs", default="soak", help="folder for the logs (default soak/)")
    parser.add_argument("--offline", action="store_true", help="without a host, to try the script itself")
    return parser.parse_args()


def check_sdk() -> None:
    """An older SDK works in part, and its failures would look like the host's."""
    installed = importlib.metadata.version("retiqo")
    if tuple(int(n) for n in re.findall(r"\d+", installed)[:3]) < NEEDS_SDK:
        sys.exit(f"This Python has version {installed} of the RetiQo SDK, and the examples need "
                 f"{'.'.join(map(str, NEEDS_SDK))} or later. Run: pipenv install")


def usable(names, args):
    """The examples that can run here: with a contract, or with an offline mode."""
    if args.offline:
        return [n for n in names if n not in NO_OFFLINE_MODE]

    def key(name):
        return "RETIQO_CONTRACT_ID_" + name.upper().replace("-", "_")
    if not args.no_open_execution and not os.getenv(key("performance-test")):
        sys.exit(f"{key('performance-test')} is not set. The open execution needs that contract; "
                 "see the README, or use --no-open-execution.")
    missing = [n for n in names if not os.getenv(key(n))]
    if missing:
        print(f"Left out, because .env has no contract ID for them: {', '.join(missing)}")
    return [n for n in names if n not in missing]


def main() -> None:
    args = parse_args()
    check_sdk()
    names = usable(args.only or ALL, args)
    if not names:
        sys.exit("No example to run.")
    if sys.platform == "darwin":  # keep the Mac awake for as long as this runs
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    sys.exit(0 if asyncio.run(Soak(args).run(names)) else 1)


if __name__ == "__main__":
    main()
