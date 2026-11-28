"""Shared helpers for the engineering-standards hook scripts.

Standard library only and compatible with Python 3.9+, because hooks run on whatever
`python3` the developer has. Every hook must fail open: an unexpected error in a hook
prints a short notice and exits 0, so a bug here never blocks someone's work.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, Optional

CONFIG_RELATIVE_PATH = Path(".claude") / "engineering-standards.json"

# Defaults when a repository has no config file. Kept deliberately gentle: guidance
# and feedback are on, anything that blocks or runs long commands is opt-in.
DEFAULT_MODES: Dict[str, str] = {
    "session_start": "on",
    "post_edit_check": "on",
    "guard_tests": "ask",
    "scan_diff": "on",
    "stop_gate": "off",
    "guard_destructive": "ask",
}

VALID_MODES: Dict[str, frozenset] = {
    "session_start": frozenset({"on", "off"}),
    "post_edit_check": frozenset({"on", "off"}),
    "guard_tests": frozenset({"ask", "block", "off"}),
    "scan_diff": frozenset({"on", "off"}),
    "stop_gate": frozenset({"on", "off"}),
    "guard_destructive": frozenset({"ask", "block", "off"}),
}

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def read_event() -> Dict[str, Any]:
    """Read the hook event JSON from stdin. An empty stdin yields an empty event."""
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    event = json.loads(raw)
    if not isinstance(event, dict):
        raise ValueError("hook input is not a JSON object")
    return event


def project_root(event: Dict[str, Any]) -> Path:
    """The directory Claude Code is working in, falling back to the process cwd."""
    cwd = event.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    return Path(cwd)


def find_config(start: Path) -> Optional[Path]:
    """Search upward from `start` for .claude/engineering-standards.json, stopping at a git root."""
    current = start.resolve()
    for directory in (current, *current.parents):
        candidate = directory / CONFIG_RELATIVE_PATH
        if candidate.is_file():
            return candidate
        if (directory / ".git").exists():
            return None
    return None


class ConfigError(ValueError):
    """The repository's engineering-standards.json is present but invalid."""


def load_config(start: Path) -> Dict[str, Any]:
    """Load and validate the repository config. Returns {} when there is none."""
    path = find_config(start)
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise ConfigError(f"{path}: invalid JSON ({err})") from err
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a JSON object")
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ConfigError(f"{path}: 'hooks' must be an object")
    for name, mode in hooks.items():
        if name not in VALID_MODES:
            raise ConfigError(f"{path}: unknown hook '{name}' (known: {', '.join(sorted(VALID_MODES))})")
        if mode not in VALID_MODES[name]:
            allowed = ", ".join(sorted(VALID_MODES[name]))
            raise ConfigError(f"{path}: hook '{name}' has mode '{mode}', expected one of: {allowed}")
    return data


def hook_mode(config: Dict[str, Any], name: str) -> str:
    return str(config.get("hooks", {}).get(name, DEFAULT_MODES[name]))


def emit_json(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload))
    sys.stdout.write("\n")


def add_context(event_name: str, text: str) -> None:
    """Add non-blocking context for Claude on this event."""
    emit_json({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}})


def pre_tool_decision(decision: str, reason: str) -> None:
    """Return a PreToolUse permission decision: 'allow', 'deny' or 'ask'."""
    emit_json(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    )


def run_hook(main: Callable[[Dict[str, Any]], int]) -> None:
    """Run a hook's main function, failing open on any unexpected error."""
    try:
        event = read_event()
        code = main(event)
    except ConfigError as err:
        sys.stderr.write(f"engineering-standards: {err}. Hook skipped; run /standards:doctor.\n")
        code = 0
    except Exception:  # noqa: BLE001 - hooks fail open by design; the traceback is reported, not hidden.
        sys.stderr.write("engineering-standards: hook error (ignored, please report):\n")
        sys.stderr.write(traceback.format_exc(limit=5))
        code = 0
    sys.exit(code)


def edited_text(tool_input: Dict[str, Any]) -> str:
    """The text an Edit/MultiEdit/Write call introduces."""
    if "content" in tool_input:
        return str(tool_input.get("content") or "")
    if "edits" in tool_input and isinstance(tool_input["edits"], list):
        return "\n".join(str(edit.get("new_string", "")) for edit in tool_input["edits"] if isinstance(edit, dict))
    return str(tool_input.get("new_string") or "")


def replaced_text(tool_input: Dict[str, Any], file_path: Optional[Path]) -> str:
    """The text an Edit/MultiEdit/Write call replaces. For Write, that is the file's current content."""
    if "content" in tool_input:
        if file_path is not None and file_path.is_file():
            try:
                return file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""
        return ""
    if "edits" in tool_input and isinstance(tool_input["edits"], list):
        return "\n".join(str(edit.get("old_string", "")) for edit in tool_input["edits"] if isinstance(edit, dict))
    return str(tool_input.get("old_string") or "")


def added_lines(old: str, new: str) -> list:
    """Lines present in `new` that were not present in `old` (multiset difference, order kept)."""
    remaining: Dict[str, int] = {}
    for line in old.splitlines():
        remaining[line] = remaining.get(line, 0) + 1
    added = []
    for line in new.splitlines():
        if remaining.get(line, 0) > 0:
            remaining[line] -= 1
        else:
            added.append(line)
    return added


def target_path(event: Dict[str, Any]) -> Optional[Path]:
    tool_input = event.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("path")
    if not raw:
        return None
    path = Path(str(raw))
    if not path.is_absolute():
        path = project_root(event) / path
    return path
