#!/usr/bin/env python3
"""PostToolUse hook: lint and type-check the file Claude just edited, and feed problems back.

Uses the project's own tool configuration. A tool that is not installed is skipped silently;
this hook never fails because a developer lacks pyright or ruff. Problems are returned with
exit code 2, which shows them to Claude (the edit itself has already happened).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from _common import hook_mode, load_config, project_root, run_hook, target_path

TIMEOUT_SECONDS = 60
MAX_REPORT_LINES = 40


def find_tool(name: str, root: Path) -> Optional[List[str]]:
    """Prefer a project-local executable (.venv, node_modules) over one on PATH."""
    for candidate in (root / ".venv" / "bin" / name, root / "node_modules" / ".bin" / name):
        if candidate.is_file():
            return [str(candidate)]
    found = shutil.which(name)
    return [found] if found else None


def run(command: Sequence[str], cwd: Path) -> Optional[str]:
    """Run a check; return its output if it failed, None if it passed or could not run."""
    try:
        result = subprocess.run(
            list(command), cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        sys.stderr.write(f"engineering-standards: skipped {command[0]} ({err})\n")
        return None
    if result.returncode == 0:
        return None
    output = (result.stdout + result.stderr).strip()
    return output or f"{Path(command[0]).name} exited with {result.returncode}"


def python_checks(path: Path, root: Path, config: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    ruff = find_tool("ruff", root)
    if ruff:
        lint = run([*ruff, "check", "--quiet", "--output-format", "concise", str(path)], root)
        if lint:
            problems.append(f"ruff check:\n{lint}")
        fmt = run([*ruff, "format", "--check", "--quiet", str(path)], root)
        if fmt:
            problems.append(f"ruff format: {path.name} is not formatted (run `ruff format {path}`)")
    checker = str(config.get("python_type_checker", "pyright"))
    if checker != "none":
        tool = find_tool(checker, root)
        if tool:
            args = [*tool, str(path)] if checker == "pyright" else [*tool, "--no-error-summary", str(path)]
            typed = run(args, root)
            if typed:
                problems.append(f"{checker}:\n{typed}")
    return problems


def configured_checks(path: Path, root: Path, config: Dict[str, Any]) -> List[str]:
    """Extra per-extension commands from the repo config, e.g. {".cs": ["dotnet", "build", "--no-restore"]}."""
    commands = config.get("post_edit_commands", {}).get(path.suffix)
    if not commands:
        return []
    argv = [str(part).replace("{file}", str(path)) for part in commands]
    output = run(argv, root)
    return [f"{' '.join(argv)}:\n{output}"] if output else []


def truncate(text: str) -> str:
    lines = text.splitlines()
    if len(lines) <= MAX_REPORT_LINES:
        return text
    return "\n".join(lines[:MAX_REPORT_LINES] + [f"... {len(lines) - MAX_REPORT_LINES} more lines"])


def main(event: Dict[str, Any]) -> int:
    root = project_root(event)
    config = load_config(root)
    if hook_mode(config, "post_edit_check") == "off":
        return 0
    path = target_path(event)
    if path is None or not path.is_file():
        return 0
    problems: List[str] = []
    if path.suffix in (".py", ".pyi"):
        problems.extend(python_checks(path, root, config))
    problems.extend(configured_checks(path, root, config))
    if not problems:
        return 0
    sys.stderr.write(
        f"Checks failed for {path.name}. Fix the cause; do not suppress it unless you can name why "
        "the rule does not apply here.\n\n" + truncate("\n\n".join(problems)) + "\n"
    )
    return 2


if __name__ == "__main__":
    run_hook(main)
