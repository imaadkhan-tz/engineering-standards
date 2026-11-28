#!/usr/bin/env python3
"""Stop hook (opt-in): run the repository's check command before Claude may finish.

Enabled with {"hooks": {"stop_gate": "on"}, "check": "make check"} in
.claude/engineering-standards.json. Runs only when the working tree has changes, so a
question-and-answer turn never pays for a test run. If the check fails, Claude is told
why and keeps working; `stop_hook_active` prevents an endless loop.
"""

from __future__ import annotations

import subprocess
from typing import Any, Dict

from _common import emit_json, hook_mode, load_config, project_root, run_hook

DEFAULT_TIMEOUT_SECONDS = 600
TAIL_LINES = 60


def has_changes(root) -> bool:
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return True  # Not a git repo or git missing: run the check rather than skip it silently.
    return result.returncode != 0 or bool(result.stdout.strip())


def main(event: Dict[str, Any]) -> int:
    if event.get("stop_hook_active"):
        return 0
    root = project_root(event)
    config = load_config(root)
    if hook_mode(config, "stop_gate") != "on":
        return 0
    command = config.get("check")
    if not command:
        emit_json({"systemMessage": "engineering-standards: stop_gate is on but no 'check' command is configured."})
        return 0
    if not has_changes(root):
        return 0
    timeout = int(config.get("check_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    # A list is run as an argument vector; a string goes through the shell so `a && b` works.
    # Either way the command comes from the repository's own config, written by its maintainers.
    as_list = isinstance(command, list)
    if as_list:
        command = [str(part) for part in command]
    display = " ".join(command) if as_list else str(command)
    try:
        result = subprocess.run(
            command, cwd=root, shell=not as_list, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        emit_json({"decision": "block", "reason": f"`{display}` did not finish within {timeout}s. Find out why before finishing."})
        return 0
    if result.returncode == 0:
        return 0
    tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-TAIL_LINES:])
    emit_json(
        {
            "decision": "block",
            "reason": (
                f"The project check `{display}` failed (exit {result.returncode}). Fix the cause before "
                f"reporting done; do not weaken tests or suppress checks to get green.\n\n{tail}"
            ),
        }
    )
    return 0


if __name__ == "__main__":
    run_hook(main)
