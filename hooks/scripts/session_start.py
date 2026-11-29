#!/usr/bin/env python3
"""SessionStart hook: inject core/CORE.md so the operating rules survive /clear and compaction.

It also records where the repository stood when the session began (HEAD and a fingerprint of
the dirty tree), so stop_gate can tell whether this session changed anything, and tells the user
once when the repo config names commands they have not approved.
"""

from __future__ import annotations

from typing import Any, Dict

from _common import (
    PLUGIN_ROOT,
    emit_json,
    hook_mode,
    load_config,
    load_session,
    project_root,
    prune_sessions,
    run_hook,
    save_session,
    unapproved_notice,
    worktree_state,
)


def record_baseline(event: Dict[str, Any], root) -> None:
    """Keep the first state seen in this session; a resume or compaction must not move it."""
    current = worktree_state(root)
    if current is None:
        return
    state = load_session(event)
    baselines = state.setdefault("baselines", {})
    if current["top"] not in baselines:
        baselines[current["top"]] = {"head": current["head"], "tree": current["tree"]}
        save_session(event, state)


def main(event: Dict[str, Any]) -> int:
    root = project_root(event)
    config = load_config(root)
    output: Dict[str, Any] = {}
    if event.get("session_id"):
        prune_sessions()
        if hook_mode(config, "stop_gate") == "on":
            record_baseline(event, root)
    notice = unapproved_notice(event, root, config)
    if notice:
        output["systemMessage"] = notice
    # A resumed session already carries the rules from its first start.
    if hook_mode(config, "session_start") != "off" and event.get("source") != "resume":
        core = (PLUGIN_ROOT / "core" / "CORE.md").read_text(encoding="utf-8")
        output["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": core}
    if output:
        emit_json(output)
    return 0


if __name__ == "__main__":
    run_hook(main)
