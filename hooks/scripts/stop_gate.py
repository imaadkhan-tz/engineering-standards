#!/usr/bin/env python3
"""Stop hook (opt-in): run the repository's check command before Claude may finish.

Enabled with {"hooks": {"stop_gate": "on"}, "check": "make check"} in
.claude/engineering-standards.json, and only after the user has approved that check command
(approve.py). It runs when the repository differs from its state at session start (commits
included) and from the last state that passed, so a question-and-answer turn never pays for a
test run. If the check fails, Claude is told why and keeps working. On the retry
(`stop_hook_active`) the check runs again; if it still fails, Claude may stop and the user is
told the check is failing.
"""

from __future__ import annotations

import subprocess
from typing import Any, Dict, List

from _common import (
    approval,
    approve_hint,
    command_argv,
    emit_json,
    hook_mode,
    load_config,
    load_session,
    project_root,
    run_hook,
    save_session,
    worktree_state,
)

DEFAULT_TIMEOUT_SECONDS = 600
TAIL_LINES = 60
RETRY_TAIL_LINES = 15


def tail(text: str, lines: int) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def unchanged(event: Dict[str, Any], current: Any) -> bool:
    """True when the work tree matches the session's starting state or the last state that passed."""
    if current is None:
        return False  # Not a git work tree: run the check rather than skip it silently.
    state = load_session(event)
    top = current["top"]
    known = [state.get("baselines", {}).get(top), state.get("passed", {}).get(top)]
    fingerprint = {key: current[key] for key in ("head", "tree")}
    return any(isinstance(entry, dict) and entry == fingerprint for entry in known)


def remember_pass(event: Dict[str, Any], current: Any) -> None:
    if current is None:
        return
    state = load_session(event)
    state.setdefault("passed", {})[current["top"]] = {"head": current["head"], "tree": current["tree"]}
    save_session(event, state)


def main(event: Dict[str, Any]) -> int:
    root = project_root(event)
    config = load_config(root)
    if hook_mode(config, "stop_gate") != "on":
        return 0
    command = config.get("check")
    if not command:
        emit_json({"systemMessage": "engineering-standards: stop_gate is on but no 'check' command is configured."})
        return 0
    argv, problem = command_argv(command)
    if problem:
        emit_json({"systemMessage": f"engineering-standards: stop_gate did not run the check: {problem}"})
        return 0
    config_path, _, approved = approval(root, config)
    display = " ".join(argv)
    if not approved and config_path is not None:
        emit_json(
            {
                "systemMessage": (
                    f"engineering-standards: stop_gate did not run `{display}` because you have not approved the "
                    f"commands in {config_path}. Review them, then run {approve_hint(config_path)}."
                )
            }
        )
        return 0
    current = worktree_state(root)
    if unchanged(event, current):
        return 0
    retry = bool(event.get("stop_hook_active"))
    timeout = int(config.get("check_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    try:
        result = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        failure, output = f"did not finish within {timeout}s", ""
    except OSError as err:
        emit_json({"systemMessage": f"engineering-standards: stop_gate could not run `{display}`: {err}"})
        return 0
    else:
        if result.returncode == 0:
            # Fingerprint again: a check may leave untracked artifacts, and those are part of what passed.
            remember_pass(event, worktree_state(root))
            return 0
        failure, output = f"failed (exit {result.returncode})", result.stdout + result.stderr
    if retry:
        lines: List[str] = [
            f"engineering-standards: the project check `{display}` still {failure} after Claude's retry. "
            "Claude was allowed to stop; the work is not verified."
        ]
        if output.strip():
            lines.append(tail(output, RETRY_TAIL_LINES))
        emit_json({"systemMessage": "\n".join(lines)})
        return 0
    emit_json(
        {
            "decision": "block",
            "reason": (
                f"The project check `{display}` {failure}. Fix the cause before reporting done; do not weaken "
                f"tests or suppress checks to get green.\n\n{tail(output, TAIL_LINES)}"
            ).rstrip(),
        }
    )
    return 0


if __name__ == "__main__":
    run_hook(main)
