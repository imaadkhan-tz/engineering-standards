#!/usr/bin/env python3
"""PreToolUse hook: catch edits that weaken tests to get a green run.

Flags edits to test files that add skip/ignore markers, remove test cases, remove
assertions, or add assertions that cannot fail. In the default "ask" mode the edit
needs a human's approval; in "block" mode it is denied and the reason goes to Claude.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from _common import (
    edited_text,
    hook_mode,
    load_config,
    pre_tool_decision,
    project_root,
    replaced_text,
    run_hook,
    target_path,
)

TEST_FILE = re.compile(
    r"(^|/)(test_[^/]*\.py|[^/]*_test\.py|conftest\.py|[^/]*Tests?\.cs)$|(^|/)(tests?|[^/]*\.Tests?)/",
    re.IGNORECASE,
)

SKIP_MARKERS = re.compile(
    r"@pytest\.mark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail)\(|@unittest\.(skip|skipIf|skipUnless|expectedFailure)\b"
    r"|\[(Fact|Theory|Test|TestMethod|TestCase)\s*\([^)\]]*\bSkip\s*=|\[Ignore\b|\[Explicit\b|Assert\.Inconclusive\(",
)

TEST_CASE = re.compile(
    r"^\s*(async\s+)?def\s+test_\w*|\[(Fact|Theory|Test|TestMethod|TestCase)\b", re.MULTILINE
)

ASSERTION = re.compile(
    r"^\s*assert\b|\bself\.assert\w+\(|\bpytest\.raises\(|\bAssert\.\w+\(|\.Should\w*\(|\bShouldly\b|\bExpect\(",
    re.MULTILINE,
)

VACUOUS = re.compile(r"^\s*assert\s+(True|1|not\s+False)\s*(#.*)?$|Assert\.(True|IsTrue)\(\s*true\s*\)", re.MULTILINE)


def is_test_file(path: Optional[Path]) -> bool:
    return path is not None and bool(TEST_FILE.search(path.as_posix()))


def findings(old: str, new: str) -> List[str]:
    found: List[str] = []
    added_skips = len(SKIP_MARKERS.findall(new)) - len(SKIP_MARKERS.findall(old))
    if added_skips > 0:
        found.append(f"adds {added_skips} skip/xfail/ignore marker(s)")
    removed_cases = len(TEST_CASE.findall(old)) - len(TEST_CASE.findall(new))
    if removed_cases > 0:
        found.append(f"removes {removed_cases} test case(s)")
    removed_asserts = len(ASSERTION.findall(old)) - len(ASSERTION.findall(new))
    if removed_asserts > 0:
        found.append(f"removes {removed_asserts} assertion(s)")
    added_vacuous = len(VACUOUS.findall(new)) - len(VACUOUS.findall(old))
    if added_vacuous > 0:
        found.append("adds an assertion that cannot fail")
    return found


def main(event: Dict[str, Any]) -> int:
    config = load_config(project_root(event))
    mode = hook_mode(config, "guard_tests")
    if mode == "off":
        return 0
    path = target_path(event)
    if not is_test_file(path):
        return 0
    tool_input = event.get("tool_input") or {}
    problems = findings(replaced_text(tool_input, path), edited_text(tool_input))
    if not problems:
        return 0
    reason = (
        f"This edit to {path.name if path else 'a test file'} {', '.join(problems)}. Tests are the spec: "
        "weakening one to get green hides the bug it was catching. If the requirement really changed, "
        "say so explicitly and make the test change its own stated step."
    )
    pre_tool_decision("deny" if mode == "block" else "ask", reason)
    return 0


if __name__ == "__main__":
    run_hook(main)
