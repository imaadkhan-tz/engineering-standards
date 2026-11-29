#!/usr/bin/env python3
"""Name the plugin's skills that fit the work, so Claude loads them instead of guessing.

Skill descriptions alone are not enough: on a task the model feels sure of ("write unit tests",
"fix this bug") it often never calls the Skill tool, and the topic rules never reach it. This hook
adds one line of context naming the matching skills:

- UserPromptSubmit: matches the user's message against hooks/skill-rules.json.
- PostToolUse on Edit/MultiEdit/Write: the first edit to a Python or .NET file names that
  language pack.
- PostToolUse on Skill: records which skills are loaded, so they are not suggested again.

Each skill is suggested at most once per session. It only adds context; it never blocks.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from _common import (
    PLUGIN_ROOT,
    add_context,
    hook_mode,
    load_config,
    load_session,
    project_root,
    run_hook,
    save_session,
)

RULES_PATH = PLUGIN_ROOT / "hooks" / "skill-rules.json"
EDIT_TOOLS = frozenset({"Edit", "MultiEdit", "Write"})


def plugin_name() -> str:
    manifest = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return str(manifest["name"])


def load_rules() -> Dict[str, Any]:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def short_name(skill: str) -> str:
    """'standards:writing-tests' -> 'writing-tests'."""
    return skill.split(":", 1)[-1].strip()


def match_prompt(prompt: str, rules: Dict[str, Any]) -> List[Tuple[str, List[str]]]:
    """Skills whose prompt patterns match, languages first, then topics by number of distinct hits."""
    # Topics match the prose only: a pasted code block is full of words like "exception" or
    # "session" that say nothing about the task. Languages also look inside code.
    prose = re.sub(r"```.*?(```|$)", " ", prompt, flags=re.DOTALL)
    languages: List[Tuple[str, List[str]]] = []
    topics: List[Tuple[int, int, str, List[str]]] = []
    for order, (skill, rule) in enumerate(rules["skills"].items()):
        hits: List[str] = []
        text = prompt if rule.get("kind") == "language" else prose
        searches = [(pattern, text, False) for pattern in rule.get("prompt", [])]
        searches += [(pattern, prompt, True) for pattern in rule.get("code", [])]
        for pattern, haystack, is_code in searches:
            for found in re.finditer(pattern, haystack, re.IGNORECASE):
                # A code pattern can span many lines, so its first capture group names the part
                # that matters; for prose the whole match is the term.
                raw = found.group(1) if is_code and found.re.groups and found.group(1) else found.group(0)
                term = " ".join(raw.split()).lower()[:60]
                if term and term not in hits:
                    hits.append(term)
        if not hits:
            continue
        if rule.get("kind") == "language":
            languages.append((skill, hits))
        else:
            topics.append((-len(hits), order, skill, hits))
    topics.sort()
    limit = int(rules.get("max_topic_suggestions", 3))
    return languages + [(skill, hits) for _, _, skill, hits in topics[:limit]]


def match_file(path: str, rules: Dict[str, Any]) -> List[str]:
    name = Path(path).name
    found = []
    for skill, rule in rules["skills"].items():
        for ending in rule.get("files", []):
            if name == ending or (ending.startswith(".") and name.endswith(ending)):
                found.append(skill)
                break
    return found


def suggestion(prefix: str, picks: List[Tuple[str, List[str]]], reason: str) -> str:
    parts = []
    for skill, hits in picks:
        why = ", ".join(f'"{h}"' for h in hits[:2])
        parts.append(f"{prefix}:{skill} ({why})" if why else f"{prefix}:{skill}")
    return (
        f"engineering-standards: {reason}: {'; '.join(parts)}. Load each with the Skill tool before you "
        "write or change code; skip one only if it clearly does not apply."
    )


def main(event: Dict[str, Any]) -> int:
    config = load_config(project_root(event))
    if hook_mode(config, "skill_router") == "off":
        return 0
    rules = load_rules()
    state = load_session(event)
    router = state.setdefault("skill_router", {"loaded": [], "suggested": []})
    seen = set(router["loaded"]) | set(router["suggested"])
    name = event.get("hook_event_name")
    tool = event.get("tool_name")
    tool_input = event.get("tool_input") or {}

    if name == "PostToolUse" and tool == "Skill":
        skill = short_name(str(tool_input.get("skill") or tool_input.get("command") or ""))
        if skill in rules["skills"] and skill not in router["loaded"]:
            router["loaded"].append(skill)
            save_session(event, state)
        return 0

    if name == "UserPromptSubmit":
        picks = [(s, h) for s, h in match_prompt(str(event.get("prompt") or ""), rules) if s not in seen]
        reason = "skills that match this request"
    elif name == "PostToolUse" and tool in EDIT_TOOLS:
        path = str(tool_input.get("file_path") or "")
        picks = [(s, []) for s in match_file(path, rules) if s not in seen]
        reason = f"you are editing {Path(path).name}; the matching language skill is"
    else:
        return 0

    if not picks:
        return 0
    router["suggested"].extend(skill for skill, _ in picks)
    save_session(event, state)
    add_context(name, suggestion(plugin_name(), picks, reason))
    return 0


if __name__ == "__main__":
    run_hook(main)
