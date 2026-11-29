#!/usr/bin/env python3
"""Report on this plugin's setup in the current repository.

Run by /standards:doctor, or directly: python3 hooks/scripts/doctor.py [--approve] [repo-path]
Read-only, except that --approve records the user's approval of the commands the repository's
config asks the hooks to run (outside the repository; see approve.py).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from _common import (
    APPROVE_SCRIPT,
    PLUGIN_ROOT,
    ConfigError,
    approval,
    approve_hint,
    command_argv,
    describe_commands,
    find_config,
    load_config,
)

Check = Tuple[str, str, str]  # (status, item, detail) where status is ok | warn | fail

STEERING_WARN_LINES = 60
STEERING_FAIL_LINES = 100


def plugin_checks() -> List[Check]:
    results: List[Check] = []
    if sys.version_info < (3, 9):
        results.append(("fail", "python3", f"{sys.version.split()[0]}: hooks need 3.9+"))
    else:
        results.append(("ok", "python3", sys.version.split()[0]))
    hooks_file = PLUGIN_ROOT / "hooks" / "hooks.json"
    try:
        hooks = json.loads(hooks_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        return results + [("fail", "hooks.json", str(err))]
    for event, groups in hooks.get("hooks", {}).items():
        for group in groups:
            for handler in group.get("hooks", []):
                command = handler.get("command", "")
                script = command.split("hooks/scripts/")[-1].split('"')[0].split()[0] if "hooks/scripts/" in command else ""
                if script and not (PLUGIN_ROOT / "hooks" / "scripts" / script).is_file():
                    results.append(("fail", f"hook {event}", f"script missing: {script}"))
                elif script:
                    results.append(("ok", f"hook {event}", script))
    core = PLUGIN_ROOT / "core" / "CORE.md"
    lines = len(core.read_text(encoding="utf-8").splitlines()) if core.is_file() else 0
    results.append(("ok" if 0 < lines <= 60 else "fail", "core/CORE.md", f"{lines} lines (cap 60)"))
    return results


def tool_checks() -> List[Check]:
    results: List[Check] = []
    for tool, purpose in (
        ("git", "required for stop_gate change detection"),
        ("ruff", "Python lint/format feedback after edits"),
        ("pyright", "Python type feedback after edits (or set python_type_checker to mypy)"),
        ("uv", "Python project and dependency management"),
        ("dotnet", ".NET builds and analyzers"),
    ):
        path = shutil.which(tool)
        version = ""
        if path:
            try:
                out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15, check=False)
                version = (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr).strip() else ""
            except (OSError, subprocess.TimeoutExpired):
                version = "installed (version check failed)"
        results.append(("ok" if path else "warn", tool, version if path else f"not found: {purpose}"))
    return results


def repo_checks(repo: Path) -> List[Check]:
    results: List[Check] = []
    config_path = find_config(repo)
    if config_path is None:
        results.append(("warn", "config", "no .claude/engineering-standards.json (defaults apply; /standards:setup writes one)"))
    else:
        try:
            config = load_config(repo)
            results.append(("ok", "config", str(config_path)))
            if config.get("hooks", {}).get("stop_gate") == "on":
                if not config.get("check"):
                    results.append(("fail", "config", "stop_gate is on but 'check' is not set"))
                else:
                    _, problem = command_argv(config["check"])
                    if problem:
                        results.append(("fail", "check", problem))
            _, surface, approved = approval(repo, config)
            for line in describe_commands(surface):
                if approved:
                    results.append(("ok", "approved command", line))
                else:
                    results.append(("warn", "unapproved command", f"{line}: not run until you approve it"))
            if surface and not approved:
                results.append(("warn", "approval", f"review the commands above, then run {approve_hint(config_path)}"))
        except ConfigError as err:
            results.append(("fail", "config", str(err)))
    steering = [p for p in (repo / "CLAUDE.md", repo / ".claude" / "CLAUDE.md", repo / "AGENTS.md",
                            repo / ".github" / "copilot-instructions.md") if p.is_file()]
    real = {p.resolve() for p in steering}
    for path in steering:
        lines = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        status = "ok" if lines <= STEERING_WARN_LINES else "warn" if lines <= STEERING_FAIL_LINES else "fail"
        detail = f"{lines} lines (warn over {STEERING_WARN_LINES}, fail over {STEERING_FAIL_LINES})"
        results.append((status, path.relative_to(repo).as_posix(), detail + ("" if status == "ok" else ": run /standards:audit-claude-md")))
    if len(real) > 1:
        results.append(("warn", "steering files", f"{len(real)} separate files; keep one and make the others one-line pointers"))
    return results


def main() -> int:
    args = sys.argv[1:]
    if "--approve" in args:
        return subprocess.run([sys.executable, str(APPROVE_SCRIPT), *args], check=False).returncode
    repo = Path(args[0]).resolve() if args else Path.cwd()
    sections = (("Plugin", plugin_checks()), ("Tools", tool_checks()), (f"Repository {repo}", repo_checks(repo)))
    worst = "ok"
    for title, checks in sections:
        print(f"\n{title}")
        for status, item, detail in checks:
            print(f"  [{status:4}] {item}: {detail}")
            if status == "fail" or (status == "warn" and worst == "ok"):
                worst = status
    print(f"\nOverall: {worst}")
    return 1 if worst == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
