# Copyright 2026 Loreum Digital Inc
# SPDX-License-Identifier: Apache-2.0
"""
Asks for what the portal shows one company, and keeps it for that company's program.

    python examples/two-suppliers/configure.py buyer      (or frames, or motors)

It writes .env.<company> and .retiqo/<company>/devices.txt at the root of the repository. Git ignores both.
"""
import argparse
import getpass
import os
import re
import sys

from company import COMPANIES, REPO_ROOT, settings_file

UUID = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
WHERE = {
    "buyer": "Your contract's page (Applications, your application, the contract) and Hosts show these.",
    "frames": "The page of the contract under Joined shows these.",
    "motors": "The page of the contract under Joined shows these.",
}


def ask(what: str, pattern: str, hint: str, secret: bool = False) -> str:
    while True:
        answer = (getpass.getpass if secret else input)(f"{what}: ").strip()
        if re.fullmatch(pattern, answer, re.IGNORECASE):
            return answer
        print(f"  That does not look right. {hint}")


def write_private(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:  # readable by you only
        file.write(text)


def main() -> None:
    parser = argparse.ArgumentParser(description="Keep one company's settings for its program")
    parser.add_argument("company", choices=COMPANIES)
    company = parser.parse_args().company
    path, folder = settings_file(company), REPO_ROOT / ".retiqo" / company
    print(WHERE[company])
    values = {
        "RETIQO_HOST_URL": ask("Host URL", r"wss?://\S+", "It begins with wss://"),
        "RETIQO_APP_ID": ask("Application ID", UUID, "It has 36 characters"),
    }
    if company == "buyer":
        values["RETIQO_CONTRACT_ID"] = ask("Contract ID", UUID, "It has 36 characters")
    values["RETIQO_CONTRACT_SHA256"] = ask("Fingerprint of the contract", r"[0-9a-f]{64}", "It has 64 characters")
    token = ask("Enrollment token of your agent (not shown)", UUID + r"\.\S+", "It is <agent ID>.<secret>. Copy it whole", secret=True)
    values["RETIQO_DEVICES_FILE"] = f".retiqo/{company}/devices.txt"
    values["RETIQO_CREDENTIALS_FILE"] = f".retiqo/{company}/credentials.json"
    write_private(folder / "devices.txt", token + "\n")
    write_private(path, "".join(f"{name}={value}\n" for name, value in values.items()))
    program = "buyer.py" if company == "buyer" else f"supplier.py {company}"
    print(f"\nSaved in {path.name} and .retiqo/{company}/. Start your program with:\n\n    python examples/two-suppliers/{program}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
