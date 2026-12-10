"""Fail when tracked text contains data that must not be published.

This is a release gate, not a secret scanner.  It looks for the concrete
classes of personal/bench data that appeared in this project's history:
private IPs, Rigol serial numbers, Windows user paths and Codex token paths.

Run before creating a public repository:

    python scripts/check_personal_info.py
    python scripts/check_personal_info.py --history
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PRIVATE_IP = re.compile(
    r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))"
    r"\.\d{1,3}\.\d{1,3}\b"
)
SERIAL = re.compile(r"\bDS1Z[A-Z0-9]{8,}\b")
USER_PATH = re.compile(
    r"(?:C:[\\/]Users[\\/]|/c/Users[\\/])([^\\/\s\"'<>]+)"
)
JSON_USER_PATH = re.compile(
    r"C:" + r"\\\\" + r"Users" + r"\\\\" + r"([^\\\s\"'<>]+)"
)
CODEX_PATH = re.compile(
    r"(?:C:[\\/]+Users[\\/]+|" + "/c/Users/" + r")(?P<user>[^\\/\s\"'<>]+)"
    r"[\\/]+\.codex[\\/]+(?:ws-token|sessions)"
)

ALLOWED_IPS = {
    "192.168.1.0",   # documentation subnet
    "192.168.1.1",   # discovery.py default gateway
    "192.168.1.50",  # documentation example
    "10.0.0.0",      # oversized-subnet validation test
    "172.18.8.39",   # LXI welcome-page placeholder documented as untrusted
}
ALLOWED_SERIALS = {
    "DS1Z00000000",
    "DS1Z00000001",  # documented LXI placeholder
    "DS1ZC000000000",  # synthetic *IDN? fixture
}
ALLOWED_USERS = {"<user>", "Public", "WDAGUtilityAccount"}


def find_findings(text: str) -> list[str]:
    findings: list[str] = []
    for match in PRIVATE_IP.finditer(text):
        if match.group(0) not in ALLOWED_IPS:
            findings.append(f"private IP {match.group(0)}")
    for match in SERIAL.finditer(text):
        if match.group(0) not in ALLOWED_SERIALS:
            findings.append(f"instrument serial {match.group(0)}")
    for match in USER_PATH.finditer(text):
        if match.group(1) not in ALLOWED_USERS:
            findings.append(f"Windows user path {match.group(0)}")
    for match in JSON_USER_PATH.finditer(text):
        if match.group(1) not in ALLOWED_USERS:
            findings.append(f"JSON Windows user path {match.group(0)}")
    for match in CODEX_PATH.finditer(text):
        if match.group("user") not in ALLOWED_USERS:
            findings.append(f"Codex path {match.group(0)}")
    return findings


def tracked_files() -> list[Path]:
    output = subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT
    )
    return [
        ROOT / item.decode("utf-8", "surrogateescape")
        for item in output.split(b"\0")
        if item
    ]


def check_worktree() -> list[str]:
    problems: list[str] = []
    for path in tracked_files():
        try:
            raw = path.read_bytes()
        except OSError as exc:
            problems.append(f"{path.relative_to(ROOT)}: {exc}")
            continue
        if b"\0" in raw:
            continue
        text = raw.decode("utf-8", "replace")
        for finding in find_findings(text):
            problems.append(f"{path.relative_to(ROOT)}: {finding}")
    return problems


def check_history() -> list[str]:
    """Scan every added line in every reachable commit's patch."""
    output = subprocess.check_output(
        ["git", "log", "--all", "-p", "--no-color", "--format=commit %H"],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    problems: list[str] = []
    commit = "unknown"
    for line in output.splitlines():
        if line.startswith("commit "):
            commit = line[7:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for finding in find_findings(line[1:]):
            problems.append(f"{commit}: {finding}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--history",
        action="store_true",
        help="also scan every reachable commit patch (slow)",
    )
    args = parser.parse_args()

    problems = check_worktree()
    if args.history:
        problems.extend(check_history())
    if problems:
        print("personal/bench data found:")
        for problem in problems[:200]:
            print(" -", problem)
        if len(problems) > 200:
            print(f" ... {len(problems) - 200} more")
        return 1
    print("personal-info check clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
