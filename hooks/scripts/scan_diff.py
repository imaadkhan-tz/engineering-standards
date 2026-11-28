#!/usr/bin/env python3
"""PostToolUse hook: point out common slop in the lines Claude just added.

Looks only at added lines, so pre-existing code is never blamed. Findings are returned as
context for Claude, not as a block: each is a prompt to fix the line or justify it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from _common import (
    add_context,
    added_lines,
    edited_text,
    hook_mode,
    load_config,
    project_root,
    replaced_text,
    run_hook,
    target_path,
)

Rule = Tuple[str, "re.Pattern[str]", str]

COMMON: List[Rule] = [
    ("secret", re.compile(r"AKIA[0-9A-Z]{16}|-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bsk-[A-Za-z0-9_-]{20,}\b|xox[baprs]-[A-Za-z0-9-]{10,}"),
     "looks like a credential. Load secrets from the environment or a secret manager (SEC-5)."),
    ("secret", re.compile(r"""(?i)\b(password|passwd|secret|api_?key|access_?token|client_?secret)\b\s*[:=]\s*["'][^"'\s{}$]{8,}["']"""),
     "hard-coded secret-like value. Load it from configuration (SEC-5)."),
    ("placeholder", re.compile(r"(?i)(#|//)\s*(TODO|FIXME|XXX|HACK)\b(?![^\n]*(\b[A-Z]{2,}-\d+\b|#\d+|https?://))"),
     "TODO without a ticket. Finish it, or state it as out of scope in the hand-off with a ticket reference."),
    ("history-comment", re.compile(r"(?i)(#|//)\s*(added|updated|changed|modified|fixed|removed|new:)\b.{0,40}\b(to|for|by|the|this)\b"),
     "comment narrates change history. History belongs in the commit message (DOC-1)."),
]

PYTHON: List[Rule] = [
    ("bare-except", re.compile(r"^\s*except\s*:"), "bare except catches everything, including bugs and KeyboardInterrupt (ERR-1)."),
    ("broad-except", re.compile(r"^\s*except\s+(Base)?Exception\s*(as\s+\w+)?\s*:\s*(pass|return\b.*|continue)?\s*$"),
     "broad except. Catch the specific failure you can handle, or let it reach the boundary handler (ERR-1, ERR-2)."),
    ("swallow", re.compile(r"^\s*(pass|return\s+(None|\[\]|\{\}|\"\"|''|0|False)|continue)\s*$"), ""),
    ("type-ignore", re.compile(r"#\s*type:\s*ignore(?!\[[\w,-]+\]\s*#\s*\S)"),
     "type: ignore needs an error code and a reason, e.g. `# type: ignore[attr-defined]  # stub missing upstream`."),
    ("noqa", re.compile(r"#\s*noqa(?!:\s*[A-Z]+\d+)"), "blanket noqa. Name the rule code and why it does not apply."),
    ("tls-off", re.compile(r"verify\s*=\s*False|ssl\._create_unverified_context|CERT_NONE"), "disables TLS verification (SEC-3)."),
    ("unsafe-deserialize", re.compile(r"\bpickle\.loads?\(|\byaml\.load\((?![^)]*SafeLoader)|\beval\(|\bexec\("), "unsafe deserialization or code execution on data (SEC-3)."),
    ("shell", re.compile(r"shell\s*=\s*True"), "shell=True. Pass an argument list instead (SEC-3)."),
    ("naive-datetime", re.compile(r"datetime\.(utcnow|now)\(\s*\)"), "naive datetime. Use datetime.now(UTC) or an injected clock."),
    ("print", re.compile(r"^\s*print\("), "print in service code. Use the structured logger (OBS-1)."),
    ("fstring-log", re.compile(r"\b(log|logger|logging)\.(debug|info|warning|error|exception|critical)\(\s*f[\"']"),
     "f-string in a log call. Pass structured fields instead (OBS-1)."),
    ("no-timeout", re.compile(r"\brequests\.(get|post|put|patch|delete|head)\((?![^)]*timeout)"), "HTTP call without a timeout (REL-1)."),
    ("blocking-sleep", re.compile(r"^\s*time\.sleep\("), "time.sleep. In async code this blocks the loop; in tests, wait for the real signal (CONC-1, TST-5)."),
    ("stub", re.compile(r"^\s*raise\s+NotImplementedError\b"), "NotImplementedError in a change presented as complete. Implement it or state it as out of scope."),
]

CSHARP: List[Rule] = [
    ("empty-catch", re.compile(r"catch\s*(\([^)]*\))?\s*\{\s*\}"), "empty catch swallows the failure (ERR-2)."),
    ("rethrow", re.compile(r"\bthrow\s+\w+\s*;"), "`throw ex;` resets the stack trace. Use `throw;` or wrap with an inner exception (ERR-3)."),
    ("sync-over-async", re.compile(r"\.Result\b|\.Wait\(\s*\)|\.GetAwaiter\(\)\.GetResult\(\)"), "blocks on async work. Await it all the way (CONC-1)."),
    ("async-void", re.compile(r"\basync\s+void\b"), "async void crashes the process on exceptions. Return Task."),
    ("new-httpclient", re.compile(r"new\s+HttpClient\s*\("), "new HttpClient per use exhausts sockets. Use IHttpClientFactory."),
    ("datetime-now", re.compile(r"\bDateTime\.(Now|UtcNow)\b"), "inject TimeProvider instead of reading the clock directly."),
    ("pragma", re.compile(r"#pragma\s+warning\s+disable(?![^\n]*//\s*\S)"), "warning suppressed without a reason comment."),
    ("interpolated-log", re.compile(r"\bLog(Trace|Debug|Information|Warning|Error|Critical)\(\s*\$\""), "interpolated log message. Use a message template (CA2254)."),
    ("stub", re.compile(r"throw\s+new\s+NotImplementedException\("), "NotImplementedException in a change presented as complete."),
]

TEST_PATH = re.compile(r"(^|/)(tests?|[^/]*\.Tests?)/|(^|/)test_[^/]*\.py$|_test\.py$|Tests?\.cs$", re.IGNORECASE)
SCRIPT_PATH = re.compile(r"(^|/)(scripts?|tools?|bin)/|(^|/)(manage|setup|noxfile|conftest)\.py$")


def rules_for(path: Path) -> List[Rule]:
    if path.suffix in (".py", ".pyi"):
        return COMMON + PYTHON
    if path.suffix == ".cs":
        return COMMON + CSHARP
    if path.suffix in (".json", ".yml", ".yaml", ".toml", ".env", ".ini", ".cfg", ".config", ".ts", ".js", ".sh"):
        return [rule for rule in COMMON if rule[0] == "secret"]
    return []


def scan(path: Path, lines: List[str]) -> List[str]:
    posix = path.as_posix()
    in_tests = bool(TEST_PATH.search(posix))
    in_scripts = bool(SCRIPT_PATH.search(posix))
    results: List[str] = []
    previous = ""
    for line in lines:
        for name, pattern, message in rules_for(path):
            if not pattern.search(line):
                continue
            if name == "swallow":
                if re.match(r"^\s*except\b", previous):
                    results.append(f"`{line.strip()}` right after `{previous.strip()}`: turns a failure into a plausible value (ERR-2).")
                continue
            if in_tests and name in ("print", "blocking-sleep", "stub", "naive-datetime", "datetime-now", "secret"):
                continue
            if in_scripts and name == "print":
                continue
            results.append(f"`{line.strip()[:120]}`: {message}")
        if line.strip():
            previous = line
    return results


def main(event: Dict[str, Any]) -> int:
    config = load_config(project_root(event))
    if hook_mode(config, "scan_diff") == "off":
        return 0
    path: Optional[Path] = target_path(event)
    if path is None:
        return 0
    tool_input = event.get("tool_input") or {}
    if "content" in tool_input:
        # A Write has already replaced the file by the time PostToolUse runs, so the best baseline
        # is the committed copy; a new file has none and every line counts as added.
        baseline = git_baseline(path)
    else:
        baseline = replaced_text(tool_input, None)
    lines = added_lines(baseline, edited_text(tool_input))
    findings = scan(path, lines)
    if not findings:
        return 0
    unique = list(dict.fromkeys(findings))[:15]
    add_context(
        "PostToolUse",
        f"engineering-standards scan of lines just added to {path.name}. Fix each, or say in one line why it is "
        "correct here:\n- " + "\n- ".join(unique),
    )
    return 0


def git_baseline(path: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "show", f"HEAD:./{path.name}"], cwd=path.parent, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""


if __name__ == "__main__":
    run_hook(main)
