#!/usr/bin/env python3
"""PostToolUse hook: lint and type-check the file Claude just edited, and feed problems back.

Uses the project's own tool configuration. A tool that is not installed is skipped silently;
this hook never fails because a developer lacks pyright or ruff. Problems are returned with
exit code 2, which shows them to Claude (the edit itself has already happened).

Built-in checks (ruff, and pyright as the default type checker) run with argument vectors fixed
here. Commands that come from the repository's config (post_edit_commands, or a type checker
other than pyright) run only after the user has approved them; see approve.py.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from _common import (
    approval,
    command_argv,
    emit_json,
    git,
    hook_mode,
    load_config,
    project_root,
    run_hook,
    target_path,
    unapproved_notice,
)

TIMEOUT_SECONDS = 60
MAX_REPORT_LINES = 40

# Argument vectors per type checker; the edited file is appended. Only mypy has --no-error-summary.
CHECKER_ARGS: Dict[str, List[str]] = {
    "pyright": [],
    "basedpyright": [],
    "mypy": ["--no-error-summary"],
}

LOCAL_TOOL_DIRS = (Path(".venv") / "bin", Path("node_modules") / ".bin")


def local_tools_trusted(root: Path) -> bool:
    """Whether .venv and node_modules were created on this machine rather than checked out.

    A tool dir the developer created with `uv sync` or `npm install` holds only what they chose to
    install, and building it already ran the project's own code, so using it adds no new trust.
    A tool dir that is tracked by git arrived with the checkout and is repository-controlled, so
    it is ignored. When git cannot answer, the PATH is used instead.
    """
    if not any((root / tool_dir).is_dir() for tool_dir in LOCAL_TOOL_DIRS):
        return False
    tracked = git(["ls-files", "-z", "--", ".venv", "node_modules"], root)
    return tracked is not None and not tracked.strip("\0")


def find_tool(name: str, root: Path, use_local: bool) -> Optional[List[str]]:
    """Prefer a project-local executable (.venv, node_modules) over one on PATH."""
    if use_local:
        resolved_root = root.resolve()
        for tool_dir in LOCAL_TOOL_DIRS:
            candidate = root / tool_dir / name
            if not candidate.is_file():
                continue
            # A symlink may not lead from the tool dir into other files of the checkout.
            real = Path(os.path.realpath(candidate))
            allowed = Path(os.path.realpath(root / tool_dir.parts[0]))
            inside_repo = resolved_root in real.parents
            if inside_repo and allowed not in real.parents:
                continue
            return [str(candidate)]
    found = shutil.which(name)
    return [found] if found else None


def run(command: Sequence[str], cwd: Path) -> Optional[str]:
    """Run a check; return its output if it failed, None if it passed or could not run."""
    try:
        result = subprocess.run(
            list(command), cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None  # A missing or hung tool is skipped, never reported as a failure of the edit.
    if result.returncode == 0:
        return None
    output = (result.stdout + result.stderr).strip()
    return output or f"{Path(command[0]).name} exited with {result.returncode}"


def python_checks(path: Path, root: Path, config: Dict[str, Any], approved: bool, use_local: bool) -> List[str]:
    problems: List[str] = []
    ruff = find_tool("ruff", root, use_local)
    if ruff:
        lint = run([*ruff, "check", "--quiet", "--output-format", "concise", str(path)], root)
        if lint:
            problems.append(f"ruff check:\n{lint}")
        fmt = run([*ruff, "format", "--check", "--quiet", str(path)], root)
        if fmt:
            problems.append(f"ruff format: {path.name} is not formatted (run `ruff format {path}`)")
    checker = str(config.get("python_type_checker", "pyright"))
    if checker == "none" or (checker != "pyright" and not approved):
        return problems
    tool = find_tool(checker, root, use_local)
    if tool:
        typed = run([*tool, *CHECKER_ARGS[checker], str(path)], root)
        if typed:
            problems.append(f"{checker}:\n{typed}")
    return problems


def configured_checks(path: Path, root: Path, config: Dict[str, Any]) -> List[str]:
    """Extra per-extension commands from the repo config, e.g. {".cs": ["dotnet", "build", "--no-restore"]}."""
    command = (config.get("post_edit_commands") or {}).get(path.suffix)
    if not command:
        return []
    argv, problem = command_argv(command)
    if problem:
        return [f"post_edit_commands[{path.suffix}] was not run: {problem}"]
    argv = [part.replace("{file}", str(path)) for part in argv]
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
    _, _, approved = approval(root, config)
    use_local = local_tools_trusted(root)
    problems: List[str] = []
    if path.suffix in (".py", ".pyi"):
        problems.extend(python_checks(path, root, config, approved, use_local))
    if approved:
        problems.extend(configured_checks(path, root, config))
    notice = None if approved else unapproved_notice(event, root, config)
    if not problems:
        if notice:
            emit_json({"systemMessage": notice})
        return 0
    message = (
        f"Checks failed for {path.name}. Fix the cause; do not suppress it unless you can name why "
        "the rule does not apply here.\n\n" + truncate("\n\n".join(problems)) + "\n"
    )
    if notice:
        message += f"\nTell the user (do not approve it yourself): {notice}\n"
    sys.stderr.write(message)
    return 2


if __name__ == "__main__":
    run_hook(main)
