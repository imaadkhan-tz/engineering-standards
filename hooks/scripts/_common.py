"""Shared helpers for the engineering-standards hook scripts.

Standard library only and compatible with Python 3.9+, because hooks run on whatever
`python3` the developer has. Every hook must fail open: malformed input or an unexpected
error prints one line on stderr and exits 0, so a bug here never blocks someone's work.
Set ENGINEERING_STANDARDS_DEBUG=1 to get the full traceback instead.

Trust model: `.claude/engineering-standards.json` lives in the repository, so anything in it
that names a command (post_edit_commands, a non-default python_type_checker, the stop gate's
check) is repository-controlled code. The hooks run those commands only after the user has
approved that exact set with approve.py; the approval is stored outside the repository.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

CONFIG_RELATIVE_PATH = Path(".claude") / "engineering-standards.json"

# Defaults when a repository has no config file. Kept deliberately gentle: guidance and feedback
# are on, and anything that blocks your own session or runs long commands is opt-in. guard_agents
# blocks by default because it only binds this plugin's subagents to limits their own files state.
DEFAULT_MODES: Dict[str, str] = {
    "session_start": "on",
    "post_edit_check": "on",
    "guard_tests": "ask",
    "scan_diff": "on",
    "stop_gate": "off",
    "guard_destructive": "ask",
    "skill_router": "on",
    "guard_agents": "block",
    "subagent_start": "on",
}

VALID_MODES: Dict[str, frozenset] = {
    "session_start": frozenset({"on", "off"}),
    "post_edit_check": frozenset({"on", "off"}),
    "guard_tests": frozenset({"ask", "block", "off"}),
    "scan_diff": frozenset({"on", "off"}),
    "stop_gate": frozenset({"on", "off"}),
    "guard_destructive": frozenset({"ask", "block", "off"}),
    "skill_router": frozenset({"on", "off"}),
    "guard_agents": frozenset({"ask", "block", "off"}),
    "subagent_start": frozenset({"on", "off"}),
}

# Type checkers post_edit_check knows how to run. pyright is the plugin's default and "none" runs
# nothing, so neither needs approval; the others change which program runs (and mypy imports the
# plugins named in the repository's mypy config), so they do.
TYPE_CHECKERS = frozenset({"pyright", "basedpyright", "mypy", "none"})
BUILTIN_TYPE_CHECKERS = frozenset({"pyright", "none"})

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
APPROVE_SCRIPT = PLUGIN_ROOT / "hooks" / "scripts" / "approve.py"


def plugin_name() -> str:
    """The plugin's name from plugin.json; Claude Code reports its agents as `<name>:<agent>`."""
    try:
        data = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "standards"
    return str(data.get("name") or "standards")


class MalformedInput(ValueError):
    """The hook's stdin is not the JSON object Claude Code sends."""


def read_event() -> Dict[str, Any]:
    """Read the hook event JSON from stdin. An empty stdin yields an empty event."""
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        event = json.loads(raw)
    except json.JSONDecodeError as err:
        raise MalformedInput(f"stdin is not JSON ({err.msg})") from err
    if not isinstance(event, dict):
        raise MalformedInput("stdin is not a JSON object")
    if event.get("tool_input") is not None and not isinstance(event["tool_input"], dict):
        raise MalformedInput("tool_input is not a JSON object")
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
    checker = data.get("python_type_checker", "pyright")
    if checker not in TYPE_CHECKERS:
        raise ConfigError(
            f"{path}: python_type_checker is {checker!r}, expected one of: {', '.join(sorted(TYPE_CHECKERS))}"
        )
    commands = data.get("post_edit_commands", {})
    if not isinstance(commands, dict):
        raise ConfigError(f"{path}: 'post_edit_commands' must be an object of extension -> command")
    for suffix, command in commands.items():
        if not _is_command(command):
            raise ConfigError(f"{path}: post_edit_commands[{suffix!r}] must be a command string or a list of strings")
    if "check" in data and data["check"] not in (None, "") and not _is_command(data["check"]):
        raise ConfigError(f"{path}: 'check' must be a command string or a list of strings")
    timeout = data.get("check_timeout_seconds", 600)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise ConfigError(f"{path}: 'check_timeout_seconds' must be a positive integer")
    return data


def _is_command(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, list) and bool(value) and all(isinstance(part, str) for part in value)


SHELL_OPERATOR = re.compile(r"^[|&;<>()]+$")


def command_argv(command: Any) -> Tuple[List[str], Optional[str]]:
    """Turn a configured command into an argument vector, without a shell.

    A list is used as is. A string is split the way a POSIX shell splits words, but no shell
    runs it: operators, redirections and variables would be passed through literally, so a
    string that contains them is refused with the explicit form to use instead.
    Returns (argv, problem); argv is empty when there is a problem.
    """
    if isinstance(command, list):
        return [str(part) for part in command], None
    text = str(command)
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
        argv = shlex.split(text)
    except ValueError as err:
        return [], f"cannot split {text!r} into arguments ({err})"
    if any(SHELL_OPERATOR.match(token) for token in tokens) or "$" in text or "`" in text:
        return [], (
            f"{text!r} uses shell syntax, and the hooks do not run commands through a shell. "
            f'Write it as ["sh", "-c", {json.dumps(text)}] if a shell is what you want.'
        )
    return argv, None


def hook_mode(config: Dict[str, Any], name: str) -> str:
    return str(config.get("hooks", {}).get(name, DEFAULT_MODES[name]))


def git(args: List[str], cwd: Path, timeout: int = 10) -> Optional[str]:
    """Run a read-only git command; its stdout, or None if git is missing or the command failed."""
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", *args],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


# --- Approval of repository-controlled commands ------------------------------------------------


def repo_commands(config: Dict[str, Any]) -> Dict[str, Any]:
    """The commands from the repo config that an enabled hook would run. Empty: built-ins only."""
    surface: Dict[str, Any] = {}
    if hook_mode(config, "post_edit_check") != "off":
        commands = config.get("post_edit_commands") or {}
        if commands:
            surface["post_edit_commands"] = commands
        checker = config.get("python_type_checker", "pyright")
        if checker not in BUILTIN_TYPE_CHECKERS:
            surface["python_type_checker"] = checker
    if hook_mode(config, "stop_gate") == "on" and config.get("check"):
        surface["check"] = config["check"]
    return surface


def commands_digest(surface: Dict[str, Any]) -> str:
    canonical = json.dumps(surface, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def describe_commands(surface: Dict[str, Any]) -> List[str]:
    lines = []
    for suffix, command in sorted((surface.get("post_edit_commands") or {}).items()):
        shown = command if isinstance(command, str) else " ".join(command)
        lines.append(f"post_edit_commands[{suffix}]: {shown}")
    if "python_type_checker" in surface:
        lines.append(f"python_type_checker: {surface['python_type_checker']}")
    if "check" in surface:
        check = surface["check"]
        lines.append(f"check (stop_gate): {check if isinstance(check, str) else ' '.join(check)}")
    return lines


def approvals_path() -> Path:
    """Approvals live in the user's home, never in the repository the config came from.

    Not under CLAUDE_PLUGIN_DATA: that variable is only exported to hook processes, so approve.py
    run from a terminal would write somewhere the hooks never read.
    """
    return Path.home() / ".claude" / "engineering-standards" / "approved.json"


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def approval(start: Path, config: Dict[str, Any]) -> Tuple[Optional[Path], Dict[str, Any], bool]:
    """(config path, commands needing approval, whether the user approved exactly these)."""
    path = find_config(start)
    surface = repo_commands(config)
    if path is None or not surface:
        return path, surface, True
    record = _read_json(approvals_path()).get(str(path.resolve()))
    approved = isinstance(record, dict) and record.get("sha256") == commands_digest(surface)
    return path, surface, approved


def record_approval(config_path: Path, surface: Dict[str, Any]) -> None:
    store = approvals_path()
    data = _read_json(store)
    data[str(config_path.resolve())] = {
        "sha256": commands_digest(surface),
        "commands": describe_commands(surface),
        "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _write_json(store, data)


def revoke_approval(config_path: Path) -> bool:
    store = approvals_path()
    data = _read_json(store)
    if data.pop(str(config_path.resolve()), None) is None:
        return False
    _write_json(store, data)
    return True


def approve_hint(config_path: Path) -> str:
    repo = config_path.parent.parent
    return f'/standards:doctor --approve, or in a terminal: python3 "{APPROVE_SCRIPT}" --approve "{repo}"'


def unapproved_notice(event: Dict[str, Any], start: Path, config: Dict[str, Any], once: bool = True) -> Optional[str]:
    """A one-line notice for the user when repo commands are waiting for approval, else None.

    With once=True the notice is given once per session for each distinct set of commands.
    """
    path, surface, approved = approval(start, config)
    if approved or path is None:
        return None
    digest = commands_digest(surface)
    if once:
        state = load_session(event)
        notified = [d for d in state.get("notified", []) if isinstance(d, str)]
        if digest in notified:
            return None
        state["notified"] = (notified + [digest])[-20:]
        save_session(event, state)
    return (
        f"engineering-standards: {path} asks the hooks to run commands you have not approved, so they "
        f"will not run: {'; '.join(describe_commands(surface))}. Review them, then run {approve_hint(path)}."
    )


# --- Per-session state ---------------------------------------------------------------------------

SESSION_MAX_AGE_SECONDS = 14 * 24 * 3600


def state_dir() -> Path:
    base = os.environ.get("CLAUDE_PLUGIN_DATA")
    root = Path(base) if base else Path.home() / ".claude" / "engineering-standards"
    return root / "sessions"


def _session_file(event: Dict[str, Any]) -> Optional[Path]:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("session_id") or ""))[:128]
    return state_dir() / f"{safe}.json" if safe else None


def load_session(event: Dict[str, Any]) -> Dict[str, Any]:
    path = _session_file(event)
    return _read_json(path) if path else {}


def save_session(event: Dict[str, Any], data: Dict[str, Any]) -> None:
    """Best effort: state that cannot be written only costs an extra check run or notice."""
    path = _session_file(event)
    if path is None:
        return
    try:
        _write_json(path, data)
    except OSError:
        pass


def prune_sessions() -> None:
    cutoff = time.time() - SESSION_MAX_AGE_SECONDS
    try:
        for old in state_dir().glob("*.json"):
            if old.stat().st_mtime < cutoff:
                old.unlink()
    except OSError:
        pass


def worktree_state(start: Path) -> Optional[Dict[str, str]]:
    """HEAD plus a fingerprint of every changed or untracked file, or None outside a git work tree.

    The fingerprint covers `git status` and each listed file's size and mtime, so a commit, a new
    edit to an already-dirty file, and a new untracked file all change it.
    """
    top = git(["rev-parse", "--show-toplevel"], start)
    if top is None or not top.strip():
        return None
    top = top.strip()
    status = git(["status", "--porcelain=v1", "-z", "--untracked-files=all"], Path(top))
    if status is None:
        return None
    head = (git(["rev-parse", "--verify", "--quiet", "HEAD"], Path(top)) or "").strip()
    digest = hashlib.sha256(status.encode("utf-8", "surrogateescape"))
    fields = status.split("\0")
    index = 0
    while index < len(fields):
        entry = fields[index]
        index += 1
        if len(entry) < 4:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:
            index += 1  # the rename or copy source follows as its own field
        name = entry[3:]
        try:
            info = os.lstat(os.path.join(top, name))
        except OSError:
            continue
        digest.update(f"{name}\0{info.st_size}\0{info.st_mtime_ns}\0".encode("utf-8", "surrogateescape"))
    return {"top": top, "head": head, "tree": digest.hexdigest()}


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
    """Run a hook's main function, failing open: any error is one line on stderr and exit 0."""
    hook = Path(sys.argv[0]).name
    try:
        event = read_event()
        code = main(event)
    except ConfigError as err:
        sys.stderr.write(f"engineering-standards: {err}. Hook skipped; run /standards:doctor.\n")
        code = 0
    except MalformedInput as err:
        sys.stderr.write(f"engineering-standards: {hook} skipped: malformed hook input: {err}.\n")
        code = 0
    except Exception as err:  # noqa: BLE001 - hooks fail open by design; the error is reported, not hidden.
        if os.environ.get("ENGINEERING_STANDARDS_DEBUG"):
            sys.stderr.write(traceback.format_exc())
        else:
            frame = traceback.extract_tb(err.__traceback__)[-1]
            where = f"{Path(frame.filename).name}:{frame.lineno}"
            message = " ".join(str(err).split())[:200]
            sys.stderr.write(
                f"engineering-standards: {hook} skipped after an error: {type(err).__name__}: {message} "
                f"({where}; set ENGINEERING_STANDARDS_DEBUG=1 for the traceback, and please report it).\n"
            )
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
