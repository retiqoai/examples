<!-- Copyright 2026 Loreum Digital Inc. SPDX-License-Identifier: Apache-2.0 -->

# Performance test: how fast records reach other agents, and whether all of them do

A writer and three readers share an execution.

1. The writer changes one record again and again, one change at a time. That gives the latency of a single change, from the call until each reader has it.
2. It writes a batch of records as fast as it can and changes each of them three times. That gives the throughput. The latency of the batch includes waiting in line.
3. A newcomer joins and catches up with all of it.

At the end the test compares what each reader holds with what was written, and exits with 0 only if every record arrived in its last version and nothing else did.

## Run it

```bash
pipenv shell               # once, from the repository root
cd examples/performance-test
python main.py --offline                          # measures the simulation's own overhead only
python main.py                                    # against the RetiQo host configured in .env
PERF_RECORDS=2000 PERF_CONCURRENCY=100 python main.py
```

| Variable | Default | Meaning |
|---|---|---|
| `PERF_RECORDS` | 300 | Records to write |
| `PERF_CONCURRENCY` | 50 | Records in the works at once |
| `PERF_TIMEOUT_SECONDS` | 60 | How long to wait for records to arrive |

Offline figures only describe the in-process simulation. Use a RetiQo host for numbers that mean anything, and run the test close to it: every call waits for the host's answer, so the distance counts. All agents run in one Python process, so with many records the test also measures your computer.

Against a host it needs 5 agents and the contract described in the [top-level README](../../README.md#running-against-a-retiqo-host).

## Files

- `main.py`: the benchmark
- `schema.scd`: the shared memory classes only. The role `writer` may write them, the role `reader` may only read
