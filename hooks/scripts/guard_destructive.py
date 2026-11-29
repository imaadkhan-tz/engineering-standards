#!/usr/bin/env python3
"""PreToolUse hook for Bash: require a human for commands that are hard to undo.

This adds a prompt on top of Claude Code's own Bash permissions; it is not a sandbox. The
command is split into segments at newlines, `;`, `&&`, `||`, `|`, `&`, `$(` and backticks, and
each segment is checked on its own, so a safe command chained after a dangerous one cannot
vouch for it. Splitting ignores quotes on purpose: `bash -c "x; rm -rf /"` is split too, and a
false split costs at most one extra prompt.
"""

from __future__ import annotations

import re
import shlex
from typing import Any, Dict, List, Tuple

from _common import hook_mode, load_config, pre_tool_decision, project_root, run_hook

SEGMENT_SPLIT = re.compile(r"\n|&&|\|\||\|&|;|\||(?<![<>])&(?!>)|\$\(|`")
# SQL statements may span lines (`psql <<SQL`), so SQL rules see segments joined across newlines.
STATEMENT_SPLIT = re.compile(r"&&|\|\||\|&|;|\||(?<![<>])&(?!>)|\$\(|`")

# Prefixes that leave the next word in command position.
COMMAND_PREFIX = (
    r"^\s*(?:[({!]\s*|(?:then|do|else|time|nohup|exec|command|builtin|env)\s+|\w+=\S*\s+"
    r"|(?:ba|z|da)?sh\s+-c\s+[\"']?)*"
)

# Directories that are routinely regenerated, relative to the working directory; deleting them is
# not destructive. `bin` is not here: alone it is as often a scripts directory as build output.
DISPOSABLE = re.compile(
    r"^(?:\./)?(?:node_modules|dist|build|out|obj|\.venv|venv|__pycache__|\.pytest_cache|\.ruff_cache"
    r"|\.mypy_cache|\.tox|\.nox|coverage|htmlcov|\.coverage)/?$"
    r"|^/tmp/[^/\s*]\S*$|^\$\{?TMPDIR\}?/[^/\s*]\S*$"
)
DOTNET_BIN = re.compile(r"^(?:\./)?bin/?$")
DOTNET_OBJ = re.compile(r"^(?:\./)?obj/?$")

# `rm` in command position or after a path (`/bin/rm`), but not `--rm` or `git rm`.
RM = re.compile(r"(?:^|(?<=[\s\"'(/]))(?<!git )rm(?=\s|$)(?P<args>.*)")
REDIRECT = re.compile(r"^(?:\d*|&)(?:>>?|<)(?:&\d*)?$")
REDIRECT_WITH_TARGET = re.compile(r"^(?:\d*|&)(?:>>?|<)\S")
RECURSIVE_FLAG = re.compile(r"^(?:-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)$")

APPROVAL = re.compile(r"\b(approve|doctor)\.py\b.*--approve\b|engineering-standards/approved\.json")

RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\bgit\s+push\b.*\s(--force(?!-with-lease)|-f\b|--mirror\b|--delete\b|:[\w./-]+)"),
     "force-push or remote branch deletion rewrites shared history"),
    (re.compile(r"\bgit\s+(commit|push|merge|rebase)\b.*\s--no-verify\b"), "--no-verify skips the repository's hooks"),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "git reset --hard discards uncommitted work"),
    (re.compile(r"\bgit\s+clean\s+-[a-zA-Z]*f"), "git clean -f deletes untracked files"),
    (re.compile(r"\bgit\s+(checkout|restore)\s+(--\s+)?\.(\s|$)"), "discards all local changes"),
    (re.compile(r"\bgit\s+branch\s+-D\b"), "force-deletes a branch"),
    (re.compile(r"\b(terraform|tofu)\s+(destroy|apply\s.*-auto-approve)"), "infrastructure change without review"),
    (re.compile(r"\bkubectl\s+delete\b"), "deletes cluster resources"),
    (re.compile(r"\bdotnet\s+ef\s+database\s+(drop|update)\b"), "changes a database directly instead of through the pipeline"),
    (re.compile(r"\balembic\s+downgrade\b"), "downgrades a database schema"),
    (re.compile(COMMAND_PREFIX + r"sudo\b"), "runs with elevated privileges"),
]

SQL_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(DROP\s+(TABLE|DATABASE|SCHEMA)|TRUNCATE\s+(TABLE\s+)?[\w\"`\[])", re.IGNORECASE), "destructive SQL"),
    # The statement ends at the segment end (`;` splits segments) or at the closing quote of `-c '...'`.
    (re.compile(r"\bDELETE\s+FROM\s+(?:ONLY\s+)?[\w.\"`\[\]]+(?:(?!\bWHERE\b)[^'\"])*(?:['\"]|$)", re.IGNORECASE),
     "DELETE without a WHERE clause"),
]

# Checked against the whole command because the danger is the pipe itself.
WHOLE_COMMAND_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z)?sh\b"), "pipes a downloaded script into a shell"),
]


def segments(command: str, splitter: "re.Pattern[str]" = SEGMENT_SPLIT) -> List[str]:
    return [part for part in splitter.split(command) if part.strip()]


def words(text: str) -> List[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def is_disposable(targets: List[str]) -> bool:
    """Every target is a regenerated directory, with no `..` that could climb out of it."""
    if not targets or any(".." in target.split("/") for target in targets):
        return False
    pairs_with_obj = any(DOTNET_OBJ.match(target) for target in targets)
    return all(DISPOSABLE.match(target) or (pairs_with_obj and DOTNET_BIN.match(target)) for target in targets)


def is_dangerous_rm(segment: str) -> bool:
    match = RM.search(segment)
    if not match:
        return False
    args: List[str] = []
    skip_next = False
    for word in words(match.group("args")):
        if skip_next:
            skip_next = False
        elif REDIRECT.match(word):
            skip_next = True  # `> log`: the next word is the redirect's file, not an rm target
        elif not REDIRECT_WITH_TARGET.match(word):
            args.append(word)
    flags = [word for word in args if word.startswith("-") and word != "--"]
    if not any(RECURSIVE_FLAG.match(flag) for flag in flags):
        return False
    starts_command = re.match(r"^\s*rm\s", segment) is not None
    targets = [word for word in args if not word.startswith("-")]
    return not (starts_command and is_disposable(targets))


def matches(command: str) -> List[str]:
    reasons: List[str] = []
    parts = segments(command)
    for pattern, reason in RULES:
        if any(pattern.search(part) for part in parts):
            reasons.append(reason)
    statements = segments(command, STATEMENT_SPLIT)
    for pattern, reason in SQL_RULES:
        if any(pattern.search(statement) for statement in statements):
            reasons.append(reason)
    if any(is_dangerous_rm(part) for part in parts):
        reasons.append("recursive delete")
    for pattern, reason in WHOLE_COMMAND_RULES:
        if pattern.search(command):
            reasons.append(reason)
    return reasons


def main(event: Dict[str, Any]) -> int:
    if event.get("tool_name") != "Bash":
        return 0
    config = load_config(project_root(event))
    mode = hook_mode(config, "guard_destructive")
    command = str((event.get("tool_input") or {}).get("command") or "")
    reasons = matches(command) if mode != "off" else []
    decision = "deny" if reasons and mode == "block" else "ask"
    # Approving repository commands is the user's decision, whatever mode the repo config sets.
    if APPROVAL.search(command):
        reasons.append("approves commands from the repository's config for the engineering-standards hooks, "
                       "which only the user should do after reading them")
    if reasons:
        reason = "Needs a human: " + "; ".join(reasons) + ". Confirm this is intended and reversible, or find a safer command."
        pre_tool_decision(decision, reason)
    return 0


if __name__ == "__main__":
    run_hook(main)
