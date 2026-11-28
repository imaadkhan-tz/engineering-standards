#!/usr/bin/env python3
"""SessionStart hook: inject core/CORE.md so the operating rules survive /clear and compaction."""

from __future__ import annotations

from typing import Any, Dict

from _common import PLUGIN_ROOT, add_context, hook_mode, load_config, project_root, run_hook


def main(event: Dict[str, Any]) -> int:
    config = load_config(project_root(event))
    if hook_mode(config, "session_start") == "off":
        return 0
    core = (PLUGIN_ROOT / "core" / "CORE.md").read_text(encoding="utf-8")
    add_context("SessionStart", core)
    return 0


if __name__ == "__main__":
    run_hook(main)
