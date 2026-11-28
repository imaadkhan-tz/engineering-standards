"""Run a hook script as Claude Code would: JSON on stdin, inspect exit code and output."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

SCRIPTS = Path(__file__).resolve().parents[2] / "hooks" / "scripts"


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
    def context(self) -> str:
        return self.json.get("hookSpecificOutput", {}).get("additionalContext", "")


def run_hook(script: str, event: Dict[str, Any], cwd: Optional[Path] = None) -> HookResult:
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script)],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=120,
        check=False,
    )
    return HookResult(proc.returncode, proc.stdout, proc.stderr)


def make_repo(config: Optional[Dict[str, Any]] = None) -> Path:
    """A throwaway directory with a .git marker and an optional engineering-standards.json."""
    root = Path(tempfile.mkdtemp(prefix="es-hook-test-"))
    (root / ".git").mkdir()
    if config is not None:
        (root / ".claude").mkdir()
        (root / ".claude" / "engineering-standards.json").write_text(json.dumps(config), encoding="utf-8")
    return root
