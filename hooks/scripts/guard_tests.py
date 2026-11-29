#!/usr/bin/env python3
"""PreToolUse hook: catch edits that weaken tests to get a green run.

Flags edits to test files that add skip/ignore markers, remove test cases, remove
assertions, add assertions that cannot fail, or turn a comparison into a truthiness check
(`== 201` into a bare `assert r.status_code`). In the default "ask" mode the edit needs a
human's approval; in "block" mode it is denied and the reason goes to Claude.

In a file git does not track yet (a draft, or the probe file /standards:harden writes),
deleting whole test cases is allowed; every other finding still applies there.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from _common import (
    added_lines,
    edited_text,
    git,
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

# .NET assertions that compare a value, and ones that only check it exists or is truthy.
DOTNET_COMPARING = re.compile(
    r"\bAssert\.(Equal|NotEqual|StrictEqual|AreEqual|AreNotEqual|Same|AreSame|Contains|DoesNotContain|InRange|"
    r"Greater|GreaterOrEqual|Less|LessOrEqual|Matches|StartsWith|EndsWith)\(|"
    r"\.Should\(\)\.(Be|NotBe|BeEquivalentTo|Equal|Contain|HaveCount|BeGreaterThan|BeLessThan|Match)\(|"
    r"\.ShouldBe\(|\bAssert\.That\([^;]*\bIs\.(EqualTo|EquivalentTo|GreaterThan|LessThan)\b"
)
DOTNET_TRUTHY = re.compile(
    r"\bAssert\.(NotNull|IsNotNull|True|IsTrue|NotEmpty|Single)\(|\.Should\(\)\.(NotBeNull|BeTrue|NotBeEmpty)\(\)|"
    r"\.ShouldNotBeNull\(\)|\bAssert\.That\([^;]*\bIs\.(Not\.Null|True|Not\.Empty)\b"
)


def is_test_file(path: Optional[Path]) -> bool:
    return path is not None and bool(TEST_FILE.search(path.as_posix()))


def _python_assert(line: str) -> Optional[ast.expr]:
    stripped = line.strip()
    if not stripped.startswith("assert"):
        return None
    try:
        tree = ast.parse(stripped)
    except SyntaxError:
        return None
    node = tree.body[0] if len(tree.body) == 1 else None
    return node.test if isinstance(node, ast.Assert) else None


def _is_not_none(test: ast.expr) -> bool:
    return (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.IsNot)
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value is None
    )


def assertion_kind(line: str) -> Optional[str]:
    """'compare' for an assertion that pins a value, 'truthy' for one that only checks it exists."""
    test = _python_assert(line)
    if test is not None:
        if _is_not_none(test) or isinstance(test, (ast.Name, ast.Attribute, ast.Subscript, ast.Call)):
            return "truthy"
        if isinstance(test, ast.Compare):
            return "compare"
        return None
    if DOTNET_TRUTHY.search(line):
        return "truthy"
    if DOTNET_COMPARING.search(line):
        return "compare"
    return None


def weakened_comparisons(old: str, new: str) -> List[str]:
    """Comparison assertions that this edit replaces with truthiness checks."""
    removed = added_lines(new, old)
    added = added_lines(old, new)
    lost = [line for line in removed if assertion_kind(line) == "compare"]
    gained = [line for line in added if assertion_kind(line) == "truthy"]
    kept = sum(1 for line in added if assertion_kind(line) == "compare")
    if not lost or not gained or kept >= len(lost):
        return []
    return [f"`{lost[0].strip()[:80]}` becomes `{gained[0].strip()[:80]}`"]


def findings(old: str, new: str, new_file: bool = False) -> List[str]:
    found: List[str] = []
    added_skips = len(SKIP_MARKERS.findall(new)) - len(SKIP_MARKERS.findall(old))
    if added_skips > 0:
        found.append(f"adds {added_skips} skip/xfail/ignore marker(s)")
    removed_cases = len(TEST_CASE.findall(old)) - len(TEST_CASE.findall(new))
    deletes_cases_from_draft = new_file and removed_cases > 0
    if removed_cases > 0 and not deletes_cases_from_draft:
        found.append(f"removes {removed_cases} test case(s)")
    removed_asserts = len(ASSERTION.findall(old)) - len(ASSERTION.findall(new))
    if removed_asserts > 0 and not deletes_cases_from_draft:
        found.append(f"removes {removed_asserts} assertion(s)")
    added_vacuous = len(VACUOUS.findall(new)) - len(VACUOUS.findall(old))
    if added_vacuous > 0:
        found.append("adds an assertion that cannot fail")
    for change in weakened_comparisons(old, new):
        found.append(f"weakens a comparison to a truthiness check ({change})")
    return found


def untracked(path: Path) -> bool:
    """True only when git confirms the file is not tracked. If git cannot tell, the file is guarded."""
    if not path.parent.is_dir():
        return False
    listed = git(["ls-files", "-z", "--", path.name], path.parent)
    return listed is not None and not listed.strip("\0")


def main(event: Dict[str, Any]) -> int:
    config = load_config(project_root(event))
    mode = hook_mode(config, "guard_tests")
    if mode == "off":
        return 0
    path = target_path(event)
    if path is None or not is_test_file(path):
        return 0
    tool_input = event.get("tool_input") or {}
    problems = findings(replaced_text(tool_input, path), edited_text(tool_input), new_file=untracked(path))
    if not problems:
        return 0
    reason = (
        f"This edit to {path.name} {', '.join(problems)}. Tests are the spec: "
        "weakening one to get green hides the bug it was catching. If the requirement really changed, "
        "say so explicitly and make the test change its own stated step."
    )
    pre_tool_decision("deny" if mode == "block" else "ask", reason)
    return 0


if __name__ == "__main__":
    run_hook(main)
