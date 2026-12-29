#!/usr/bin/env python3
"""Documentation, secret, and checkpoint gate for this repository.

Usage:
    python scripts/checkpoint.py --check-only
    python scripts/checkpoint.py --message "feat: ..." [--tag checkpoint-v0.1.0]

Only the Python standard library is required so the gate works before the
project's own dependencies are installed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = [
    "AGENTS.md",
    "INTERFACE.md",
    "ARCHITECTURE.md",
    "CRITERIA.md",
    "PROGRESS.md",
    "CHANGELOG.md",
    "LICENSE",
    ".gitignore",
]
STATE_KEYS = ["milestone:", "updated:", "by:", "done:", "in flight:", "next:", "blocked by:"]

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    (
        "assigned secret literal",
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|client[_-]?secret)\b"
            r"\s*[=:]\s*[\"'][A-Za-z0-9_./+\-]{16,}[\"']"
        ),
    ),
]
PERSONAL_PATH_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("personal home path", re.compile(r"/(?:home|Users)/amr(?:/|\b)")),
]


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=ROOT, text=True, capture_output=True, check=check)


def is_git_repo() -> bool:
    return git("rev-parse", "--is-inside-work-tree", check=False).returncode == 0


def candidate_files() -> list[Path]:
    if not is_git_repo():
        return [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]
    out = git("ls-files", "--cached", "--others", "--exclude-standard").stdout
    return [ROOT / line for line in out.splitlines() if line and (ROOT / line).is_file()]


def scan_text(label: str, text: str, errors: list[str]) -> None:
    for name, pattern in SECRET_PATTERNS + PERSONAL_PATH_PATTERNS:
        for match in pattern.finditer(text):
            line_no = text.count("\n", 0, match.start()) + 1
            errors.append(f"{label}:{line_no}: possible {name}")


def scan_working_tree(errors: list[str]) -> int:
    files = candidate_files()
    for path in files:
        try:
            data = path.read_bytes()
        except OSError as exc:  # pragma: no cover - permission edge
            errors.append(f"{path.relative_to(ROOT)}: unreadable ({exc})")
            continue
        if b"\x00" in data[:4096]:
            continue  # binary artifact; names are still reviewed by release checks
        scan_text(str(path.relative_to(ROOT)), data.decode("utf-8", errors="replace"), errors)
    return len(files)


def scan_history(errors: list[str]) -> int:
    if not is_git_repo():
        return 0
    rev = git("rev-list", "--all", check=False)
    commits = [line for line in rev.stdout.splitlines() if line]
    if not commits:
        return 0
    diff = git("log", "--all", "--no-color", "--format=commit %H", "-p", "--unified=0", check=False).stdout
    current_commit = ""
    for line in diff.splitlines():
        if line.startswith("commit "):
            current_commit = line.split()[1][:12]
        elif line.startswith("+") and not line.startswith("+++"):
            scan_text(f"history {current_commit}", line[1:], errors)
    return len(commits)


def check_state_block(errors: list[str]) -> None:
    progress = ROOT / "PROGRESS.md"
    if not progress.exists():
        return
    lines = progress.read_text(encoding="utf-8").splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("```"))
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("```"))
    except StopIteration:
        errors.append("PROGRESS.md: missing fenced STATE block")
        return
    block = [line.strip() for line in lines[start + 1 : end] if line.strip()]
    if len(block) > 15:
        errors.append(f"PROGRESS.md: STATE block has {len(block)} lines (max 15)")
    if not block or block[0] != "STATE":
        errors.append("PROGRESS.md: STATE block must start with STATE")
    joined = "\n".join(block)
    for key in STATE_KEYS:
        if key not in joined:
            errors.append(f"PROGRESS.md: STATE block missing '{key}'")


def check_docs(errors: list[str]) -> None:
    for rel in REQUIRED_FILES:
        if not (ROOT / rel).exists():
            errors.append(f"missing required file: {rel}")
    check_state_block(errors)
    changelog = ROOT / "CHANGELOG.md"
    if changelog.exists():
        text = changelog.read_text(encoding="utf-8")
        if "## [Unreleased]" not in text:
            errors.append("CHANGELOG.md: missing '## [Unreleased]' section")
    pyproject = ROOT / "pyproject.toml"
    if pyproject.exists():
        for rel in ("README.md", "docs/TOOLS.md", "docs/DEVELOPMENT.md"):
            if not (ROOT / rel).exists():
                # README/docs are mandatory once packaging exists (R7/C8).
                errors.append(f"packaging file exists but {rel} is missing")


def run_checks() -> tuple[list[str], int, int]:
    errors: list[str] = []
    check_docs(errors)
    scanned = scan_working_tree(errors)
    commits = scan_history(errors)
    return errors, scanned, commits


def update_progress_date() -> None:
    progress = ROOT / "PROGRESS.md"
    text = progress.read_text(encoding="utf-8")
    today = dt.date.today().isoformat()
    updated = re.sub(r"(updated:\s*)\d{4}-\d{2}-\d{2}", rf"\g<1>{today}", text, count=1)
    if updated != text:
        progress.write_text(updated, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="run gates without committing")
    parser.add_argument("--message", help="Conventional Commit message for a checkpoint")
    parser.add_argument("--tag", help="annotated tag to create, e.g. checkpoint-v0.1.0")
    parser.add_argument("--allow-empty", action="store_true", help="allow a checkpoint without file changes")
    args = parser.parse_args()

    if not args.check_only and not args.message:
        parser.error("use --check-only or --message")

    if args.message:
        update_progress_date()

    errors, scanned, commits = run_checks()
    if errors:
        print("CHECKPOINT BLOCKED", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"OK: docs valid; {scanned} working files scanned; {commits} commits scanned")
    if args.check_only:
        return 0

    if not is_git_repo():
        print("CHECKPOINT BLOCKED: not a git repository", file=sys.stderr)
        return 1
    git("add", "-A")
    staged = git("diff", "--cached", "--quiet", check=False).returncode != 0
    if not staged and not args.allow_empty:
        print("CHECKPOINT BLOCKED: no changes to commit", file=sys.stderr)
        return 1
    commit_cmd = ["commit", "-m", args.message]
    if not staged:
        commit_cmd.append("--allow-empty")
    result = git(*commit_cmd, check=False)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        return result.returncode
    sha = git("rev-parse", "--short", "HEAD").stdout.strip()
    if args.tag:
        tag = git("tag", "-a", args.tag, "-m", f"Checkpoint {args.tag}: {args.message}", check=False)
        if tag.returncode != 0:
            sys.stderr.write(tag.stderr)
            return tag.returncode
        print(f"CHECKPOINT {sha} tagged {args.tag}")
    else:
        print(f"CHECKPOINT {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
