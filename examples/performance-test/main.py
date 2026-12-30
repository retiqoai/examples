# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Performance test: how fast records reach other agents, and whether all of them do.

A writer and three readers share an execution. The writer changes one record again and again, one
change at a time, which gives the latency of a single change. Then it writes a batch of records as
fast as it can and changes each of them three times, which gives the throughput. At the end a
newcomer joins and catches up. The test checks that every reader holds exactly what was written.

    python main.py --offline                    # measures the in-process simulation only
    python main.py                              # against the RetiQo host configured in .env
    PERF_RECORDS=2000 PERF_CONCURRENCY=100 python main.py

Offline numbers only show the example's own overhead. Run against a host for real figures. The writer
and the readers run in one Python process, so with many records they also measure your computer.
"""
import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

EXAMPLE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXAMPLE_DIR.parent))

from common import Checks, ExecutionSession, banner, main  # noqa: E402

RECORDS = int(os.getenv("PERF_RECORDS", "300"))
CONCURRENCY = int(os.getenv("PERF_CONCURRENCY", "50"))
ARRIVAL_TIMEOUT = float(os.getenv("PERF_TIMEOUT_SECONDS", "60"))
READERS = 3
SINGLE_CHANGES = 50
CHANGES = 3  # to each record of the batch
WORKFLOW = "performance-test"


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


def summary(milliseconds):
    return (f"{statistics.median(milliseconds):.1f} ms median, {percentile(milliseconds, 0.95):.1f} ms p95, "
            f"{percentile(milliseconds, 0.99):.1f} ms p99")


class Stopwatch:
    """Notes when each version of a record is written, and when each reader sees it."""

    def __init__(self) -> None:
        self.written = {}
        self.seen = []

    def watch(self, reader) -> None:
        seen = {}
        self.seen.append(seen)
        ingest = reader.memory.ledger.ingest

        def timed_ingest(kind, values):
            if kind == "Decision" and values.get("decisionId"):
                seen.setdefault((values["decisionId"], values.get("version")), time.perf_counter())
            ingest(kind, values)

        reader.memory.ledger.ingest = timed_ingest

    def milliseconds(self, only=lambda decision_id: True):
        return [(at[key] - written) * 1000 for at in self.seen for key, written in self.written.items()
                if key in at and only(key[0])]


async def run(offline: bool, records: int = RECORDS, concurrency: int = CONCURRENCY) -> dict:
    session = ExecutionSession(EXAMPLE_DIR, "performance-test", offline)
    checks = Checks()
    try:
        banner(f"{records} records, {concurrency} at a time, {READERS} readers")
        writer = await session.join("writer-agent", "WriterAgent", "writer")
        readers = [await session.join(f"reader-{i}", f"Reader{i}", "reader") for i in range(1, READERS + 1)]
        for agent in session.agents:
            agent.memory.log = lambda message: None  # keep the output readable
        if not offline:
            print(f"To watch it, open the portal's Overview page: {session.execution_name}")
        watch = Stopwatch()
        for reader in readers:
            watch.watch(reader)

        async def propose(decision_id):
            watch.written[decision_id, "1"] = time.perf_counter()
            await writer.memory.propose(decision_id, WORKFLOW, decision_id, proposal="v1 of " + decision_id, rationale="load test")

        async def change(decision_id):
            version = writer.memory.ledger.decisions[decision_id].version + 1
            watch.written[decision_id, str(version)] = time.perf_counter()
            await writer.memory.revise(decision_id, f"v{version} of {decision_id}", "load test")

        async def arrived(agents) -> bool:
            wanted = writer.memory.ledger
            deadline = time.perf_counter() + ARRIVAL_TIMEOUT
            while time.perf_counter() < deadline:
                if all(a.memory.ledger.same_as(wanted) for a in agents):
                    return True
                await asyncio.sleep(0.02)
            return False

        # 1. One change at a time
        await propose("PERF-ONE")
        for _ in range(SINGLE_CHANGES):
            await change("PERF-ONE")
        await arrived(readers)
        single = watch.milliseconds(lambda d: d == "PERF-ONE")

        # 2. As fast as it goes
        limit = asyncio.Semaphore(concurrency)

        async def write(i):
            async with limit:
                await propose(f"PERF-{i:06d}")
                for _ in range(CHANGES):
                    await change(f"PERF-{i:06d}")

        start = time.perf_counter()
        await asyncio.gather(*(write(i) for i in range(records)))
        write_seconds = time.perf_counter() - start
        complete = await arrived(readers)
        batch = watch.milliseconds(lambda d: d != "PERF-ONE")

        wanted = writer.memory.ledger.decisions
        missing = sum(1 for r in readers for d in wanted if d not in r.memory.ledger.decisions)
        wrong = sum(1 for r in readers for d, x in r.memory.ledger.decisions.items() if x != wanted.get(d))
        expected = len(wanted) * READERS
        checks.check("Every record reached every reader", not missing, f"{expected - missing:,} of {expected:,}")
        checks.check("Each reader holds exactly what was written, in its last version", complete and not wrong,
                     f"{wrong} differ" if wrong else f"{len(watch.written):,} versions of {len(wanted):,} records")
        checks.check("Nobody received a version that was not written",
                     all(key in watch.written for seen in watch.seen for key in seen))

        # 3. A newcomer has none of it
        start = time.perf_counter()
        newcomer = await session.join("newcomer", "Newcomer", "reader")
        caught_up = await arrived([newcomer])
        catch_up_seconds = time.perf_counter() - start
        checks.check("A newcomer catches up with everything", caught_up,
                     f"{len(newcomer.memory.ledger.decisions):,} of {len(wanted):,} records in {catch_up_seconds:.1f} s, joining included")

        banner("Results")
        # A record is registered, written and announced: three calls. A change is two.
        writes = records * (1 + CHANGES)
        print(f"  One change at a time   {summary(single)}")
        print(f"  {concurrency} records at a time  {summary(batch)}, waiting in line included")
        print(f"  Throughput             {writes / write_seconds:,.0f} versions a second, "
              f"{writes / write_seconds * READERS:,.0f} deliveries a second")
        if offline:
            print("\n(offline: this measures the in-process simulation, not a RetiQo host)")
        return {"records": records, "arrived": records - missing, "lost_percent": round(100 * missing / expected, 2),
                "median_ms": statistics.median(single), "checks": checks, "ok": checks.report("Performance test: checks")}
    except Exception as exc:
        checks.broke_off(exc)
        return {"checks": checks, "ok": checks.report("Performance test: checks")}
    finally:
        await session.close()


if __name__ == "__main__":
    main(run, __doc__.strip().splitlines()[0])
