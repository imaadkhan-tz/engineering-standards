#!/usr/bin/env python3
"""PreToolUse hook for Bash: require a human for commands that are hard to undo."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from _common import hook_mode, load_config, pre_tool_decision, project_root, run_hook

# Directories that are routinely regenerated; deleting them is not destructive.
DISPOSABLE = r"(node_modules|dist|build|out|bin|obj|\.venv|venv|__pycache__|\.pytest_cache|\.ruff_cache|\.mypy_cache|coverage|htmlcov|/tmp/\S*|\$TMPDIR\S*)"

RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\bgit\s+push\b[^\n;&|]*\s(--force(?!-with-lease)|-f\b|--mirror\b|--delete\b|:[\w./-]+)"),
     "force-push or remote branch deletion rewrites shared history"),
    (re.compile(r"\bgit\s+(commit|push|merge|rebase)\b[^\n;&|]*\s--no-verify\b"), "--no-verify skips the repository's hooks"),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "git reset --hard discards uncommitted work"),
    (re.compile(r"\bgit\s+clean\s+-[a-zA-Z]*f"), "git clean -f deletes untracked files"),
    (re.compile(r"\bgit\s+(checkout|restore)\s+(--\s+)?\.(\s|$)"), "discards all local changes"),
    (re.compile(r"\bgit\s+branch\s+-D\b"), "force-deletes a branch"),
    (re.compile(r"\brm\b(?=[^\n;&|]*\s(-[a-zA-Z]*r[a-zA-Z]*|-R|--recursive)\b)(?=[^\n;&|]*\s(-[a-zA-Z]*f[a-zA-Z]*|--force)\b)"),
     "recursive forced delete"),
    (re.compile(r"\b(DROP\s+(TABLE|DATABASE|SCHEMA)|TRUNCATE\s+(TABLE\s+)?\w)", re.IGNORECASE), "destructive SQL"),
    (re.compile(r"\bDELETE\s+FROM\s+\w+\s*(;|$|\")", re.IGNORECASE), "DELETE without a WHERE clause"),
    (re.compile(r"\b(terraform|tofu)\s+(destroy|apply\s+[^\n]*-auto-approve)"), "infrastructure change without review"),
    (re.compile(r"\bkubectl\s+delete\b"), "deletes cluster resources"),
    (re.compile(r"\bdotnet\s+ef\s+database\s+(drop|update)\b"), "changes a database directly instead of through the pipeline"),
    (re.compile(r"\balembic\s+downgrade\b"), "downgrades a database schema"),
    (re.compile(r"(^|[;&|]\s*)sudo\s"), "runs with elevated privileges"),
    (re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z)?sh\b"), "pipes a downloaded script into a shell"),
]

RM_DISPOSABLE = re.compile(r"\brm\s+-[a-zA-Z]+\s+((\./)?" + DISPOSABLE + r"/?\s*)+$")


def matches(command: str) -> List[str]:
    reasons = []
    for pattern, reason in RULES:
        if pattern.search(command):
            if reason == "recursive forced delete" and all(
                RM_DISPOSABLE.search(part.strip()) for part in re.split(r"&&|;|\|\|", command) if "rm " in part
            ):
                continue
            reasons.append(reason)
    return reasons


def main(event: Dict[str, Any]) -> int:
    config = load_config(project_root(event))
    mode = hook_mode(config, "guard_destructive")
    if mode == "off" or event.get("tool_name") != "Bash":
        return 0
    command = str((event.get("tool_input") or {}).get("command") or "")
    reasons = matches(command)
    if not reasons:
        return 0
    reason = "Needs a human: " + "; ".join(reasons) + ". Confirm this is intended and reversible, or find a safer command."
    pre_tool_decision("deny" if mode == "block" else "ask", reason)
    return 0


if __name__ == "__main__":
    run_hook(main)
