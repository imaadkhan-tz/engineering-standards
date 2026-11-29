"""Run a hook script as Claude Code would: JSON on stdin, inspect exit code and output.

Every run gets a throwaway HOME, so approvals and session state never touch the developer's
real ~/.claude, and stderr must be empty unless the test opts out with allow_stderr=True: a
hook that crashes "quietly" (exit 0, empty stdout, traceback on stderr) fails the test.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

SCRIPTS = Path(__file__).resolve().parents[2] / "hooks" / "scripts"
HOME = Path(tempfile.mkdtemp(prefix="es-hook-home-"))
GIT_IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


@dataclass
class HookResult:
    code: int
    stdout: str
    stderr: str

    @property
    def json(self) -> Dict[str, Any]:
        return json.loads(self.stdout) if self.stdout.strip() else {}

    @property
    def decision(self) -> Optional[str]:
        return self.json.get("hookSpecificOutput", {}).get("permissionDecision")

    @property
    def reason(self) -> str:
        return self.json.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    @property
    def context(self) -> str:
        return self.json.get("hookSpecificOutput", {}).get("additionalContext", "")

    @property
    def system_message(self) -> str:
        return self.json.get("systemMessage", "")


def hook_env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = dict(os.environ)
    env["HOME"] = str(HOME)
    for name in ("CLAUDE_PLUGIN_DATA", "ENGINEERING_STANDARDS_DEBUG"):
        env.pop(name, None)
    env.update(extra or {})
    return env


def run_script(script: str, args: List[str] = (), stdin: str = "", cwd: Optional[Path] = None,
               env: Optional[Dict[str, str]] = None, allow_stderr: bool = False) -> HookResult:
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=cwd,
        env=hook_env(env),
        timeout=120,
        check=False,
    )
    if not allow_stderr and proc.stderr:
        raise AssertionError(f"{script} wrote to stderr (pass allow_stderr=True if expected):\n{proc.stderr}")
    return HookResult(proc.returncode, proc.stdout, proc.stderr)


def run_hook(script: str, event: Dict[str, Any], cwd: Optional[Path] = None,
             env: Optional[Dict[str, str]] = None, allow_stderr: bool = False) -> HookResult:
    return run_script(script, stdin=json.dumps(event), cwd=cwd, env=env, allow_stderr=allow_stderr)


def make_repo(config: Optional[Dict[str, Any]] = None) -> Path:
    """A throwaway directory with a .git marker and an optional engineering-standards.json."""
    root = Path(tempfile.mkdtemp(prefix="es-hook-test-"))
    (root / ".git").mkdir()
    if config is not None:
        write_config(root, config)
    return root


def write_config(root: Path, config: Dict[str, Any]) -> None:
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / "engineering-standards.json").write_text(json.dumps(config), encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *GIT_IDENTITY, *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def git_repo(config: Optional[Dict[str, Any]] = None, commit: bool = True) -> Path:
    """A real git repository with one committed file (and the config, if any)."""
    root = Path(tempfile.mkdtemp(prefix="es-hook-git-"))
    git(root, "init", "-q")
    (root / "f.txt").write_text("x\n", encoding="utf-8")
    if config is not None:
        write_config(root, config)
    if commit:
        git(root, "add", "-A")
        git(root, "commit", "-qm", "init")
    return root


def approve(repo: Path) -> HookResult:
    result = run_script("approve.py", ["--approve", str(repo)])
    assert result.code == 0, result.stdout
    return result


def fake_tool(path: Path, marker: Path, exit_code: int = 1) -> Path:
    """An executable that appends its arguments to `marker` and exits with `exit_code`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho "$(basename "$0") $*" >> "{marker}"\necho "fake failure"\nexit {exit_code}\n',
                    encoding="utf-8")
    path.chmod(0o755)
    return path
