# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
All three companies on one computer, to try the example out:

    python examples/two-suppliers/main.py

It only starts the three programs, each with its own settings. Between real companies, each runs its own.
"""
import argparse
import signal
import subprocess
import sys
import threading

from company import COMPANIES, EXAMPLE_DIR, add_arguments, settings_file

PROGRAMS = {"buyer": ["buyer.py"], "frames": ["supplier.py", "frames"], "motors": ["supplier.py", "motors"]}


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the programs of all three companies")
    add_arguments(parser)
    options = parser.parse_args()
    missing = [c for c in COMPANIES if not settings_file(c).exists()]
    if missing:
        raise SystemExit("This example has three companies, each with its own account. Settings are missing for: "
                         + ", ".join(missing) + ".\nSee examples/two-suppliers/README.md, then run configure.py for each.")
    running, output = {}, {c: [] for c in COMPANIES}

    def follow(company: str) -> None:
        results = False
        for line in running[company].stdout:
            results = results or line.startswith("=====")
            if results:
                output[company].append(line)  # each company's checks in one piece, at the end
            elif line.strip():
                print(f"{company:<8}{line}", end="", flush=True)

    for company in COMPANIES:
        running[company] = subprocess.Popen([sys.executable, str(EXAMPLE_DIR / PROGRAMS[company][0]), *PROGRAMS[company][1:],
                                             "--wait", str(options.wait), "--answer", str(options.answer)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    readers = [threading.Thread(target=follow, args=(c,), daemon=True) for c in COMPANIES]
    for reader in readers:
        reader.start()
    try:
        for process in running.values():
            process.wait()
    except KeyboardInterrupt:  # the three got it as well, and are leaving the execution
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for process in running.values():
            process.wait()
    for reader in readers:
        reader.join(5)
    for company in COMPANIES:
        print("".join(output[company]), end="")
    failed = [c for c in COMPANIES if running[c].returncode]
    print("\n" + (f"Something failed for: {', '.join(failed)}" if failed else "All checks passed for all three companies"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
