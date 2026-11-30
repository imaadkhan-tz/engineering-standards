#!/usr/bin/env python3
"""SubagentStart hook: give subagents that can change code the four invariants from CORE.md.

session_start puts CORE.md into the main conversation only. A subagent starts with its own
prompt, so a general-purpose agent asked to "fix the flaky test" never sees "no fix without a
reproduction". This hook adds the invariants, and nothing else from CORE.md, to every subagent
that can write. Read-only agents (Explore, Plan and this plugin's reviewers) are skipped: their
prompts already set their own evidence rules, and the extra text would only cost tokens.

A SubagentStart hook cannot block or change the agent's tools; it only adds context.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from _common import PLUGIN_ROOT, add_context, hook_mode, load_config, plugin_name, project_root, run_hook

# Built-in agents that cannot edit files. Anything not listed, including custom and other
# plugins' agents, gets the invariants, because an unknown agent may write.
READ_ONLY_BUILTINS = frozenset({"Explore", "Plan", "claude-code-guide", "statusline-setup", "web-fetch"})
WRITE_TOOLS = re.compile(r"\b(?:Write|Edit|MultiEdit|NotebookEdit)\b")


def plugin_agent_can_write(agent_type: str) -> Optional[bool]:
    """For this plugin's agents (`standards:name`), whether the agent's `tools:` line can write; else None."""
    prefix, _, name = agent_type.partition(":")
    if not name or prefix != plugin_name():
        return None
    path = PLUGIN_ROOT / "agents" / f"{name}.md"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    frontmatter = text.split("---", 2)[1] if text.startswith("---") and text.count("---") >= 2 else ""
    tools = re.search(r"^tools:\s*(.*)$", frontmatter, re.MULTILINE)
    return True if tools is None else bool(WRITE_TOOLS.search(tools.group(1)))


def invariants() -> str:
    """The `## Four invariants` section of CORE.md, so the two never drift apart."""
    core = (PLUGIN_ROOT / "core" / "CORE.md").read_text(encoding="utf-8")
    match = re.search(r"^## Four invariants\n(.*?)(?=^## |\Z)", core, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError("core/CORE.md has no '## Four invariants' section")
    return "## Four invariants\n" + match.group(1).strip()


def main(event: Dict[str, Any]) -> int:
    root = project_root(event)
    config = load_config(root)
    agent_type = str(event.get("agent_type") or "")
    if not agent_type or hook_mode(config, "subagent_start") == "off":
        return 0
    can_write = plugin_agent_can_write(agent_type)
    if can_write is False or (can_write is None and agent_type in READ_ONLY_BUILTINS):
        return 0
    text = (
        "engineering-standards: this session follows these rules, and they bind you as a subagent too.\n\n"
        + invariants()
        + "\n\nIn your final report, list the commands you ran with their key output, and say plainly "
        "what you did not run or verify. The caller acts on your report, so an unverified claim becomes its bug."
    )
    add_context("SubagentStart", text)
    return 0


if __name__ == "__main__":
    run_hook(main)
