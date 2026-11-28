#!/usr/bin/env python3
"""Repository validator: `make check`.

Checks what Claude Code's own `claude plugin validate` does not: the house format for skills,
agents and rules, link integrity, rule-ID uniqueness, eval case shape, and leaks such as
hard-coded home paths or private terms. Standard library only.

Every check that iterates over a set of items fails if the set is empty: a validator that
inspects nothing must not report success.
"""

from __future__ import annotations

import fnmatch
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]

DISCIPLINE_SECTIONS = (
    "## When to use",
    "## When not to use",
    "## Process",
    "## Rules",
    "## Rationalizations to reject",
    "## Red flags",
    "## Evidence required",
    "## References",
)
PROMPT_KEYS = {
    "schema_version", "name", "description", "tags", "plugins", "runs", "expected_outcome", "model",
    "max_turns", "timeout_seconds", "allowed_tools", "append_system_prompt", "env",
}
GRADER_TYPES = {"llm", "regex", "tool_used", "tool_order", "file_exists", "baseline"}
GRADER_VIEWS = {"last_message", "trace", "files", "mock_calls"}
# A regex on `target: files` sees created paths only, so its pattern must look like a path.
FILE_LIST_PATTERN = re.compile(r"/|\\\.(?:py|cs|csproj|toml|ya?ml|json|md|txt|lock|cfg|ini|[jt]s)\b(?!\\\()")
SKILL_BODY_MAX_LINES = 300
CORE_MAX_LINES = 60
DESCRIPTION_SOFT_MAX = 500
DESCRIPTION_HARD_MAX = 1024
RULE_HEADING = re.compile(r"^###\s+([A-Z]+-\d+)\s+·\s+(MUST|SHOULD|MAY)(\s+NOT)?\s+·\s+\S", re.MULTILINE)
RULE_LINE = re.compile(r"^-\s+([A-Z]+-\d+):\s+\S", re.MULTILINE)
LINK = re.compile(r"\]\(([^)#\s]+)(#[^)]*)?\)")
PERSONA = re.compile(r"(?i)\byou are an? (elite|expert|world[- ]class|senior|seasoned)\b")
HOME_PATH = re.compile(r"/Users/[A-Za-z0-9_.-]+/|/home/(?!user/engineering-standards)[A-Za-z0-9_.-]+/|C:\\\\Users\\\\")
SEMVER = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")


@dataclass
class Report:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def error(self, where: Path, message: str) -> None:
        self.errors.append(f"{where.relative_to(ROOT)}: {message}")

    def warn(self, where: Path, message: str) -> None:
        self.warnings.append(f"{where.relative_to(ROOT)}: {message}")


def split_frontmatter(text: str) -> Tuple[Optional[Dict[str, object]], str]:
    """Parse the small YAML subset used in frontmatter: scalars, quoted strings, inline and block lists,
    and flat inline maps (`{ source: file, path: x.py }`)."""
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---", 4)
    if end == -1:
        return None, text
    block, body = text[4:end], text[end + 4 :].lstrip("\n")
    data: Dict[str, object] = {}
    current_list: Optional[List[str]] = None
    for raw in block.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith(("  - ", "- ")) and current_list is not None:
            current_list.append(unquote(raw.split("- ", 1)[1].strip()))
            continue
        if ":" not in raw:
            raise ValueError(f"cannot parse frontmatter line: {raw!r}")
        key, value = raw.split(":", 1)
        key, value = key.strip(), value.strip()
        if value == "":
            current_list = []
            data[key] = current_list
        elif value.startswith("[") and value.endswith("]"):
            data[key] = [unquote(v.strip()) for v in value[1:-1].split(",") if v.strip()]
            current_list = None
        elif value.startswith("{") and value.endswith("}"):
            data[key] = parse_inline_map(value, key)
            current_list = None
        else:
            if not (value[0] in "\"'" or value in ("true", "false")) and ": " in value:
                raise ValueError(f"unquoted ': ' in value of '{key}' (the loader drops the whole frontmatter)")
            data[key] = unquote(value)
            current_list = None
    return data, body


def split_outside_quotes(text: str, sep: str) -> List[str]:
    """Split on `sep` where it is not inside a single- or double-quoted string."""
    parts, buf, quote = [], "", ""
    for char in text:
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == sep:
            parts.append(buf)
            buf = ""
            continue
        buf += char
    if quote:
        raise ValueError(f"unterminated quote in {text!r}")
    parts.append(buf)
    return parts


def parse_inline_map(value: str, key: str) -> Dict[str, str]:
    """Parse a flat YAML flow mapping such as `{ source: file, path: app/main.py }`."""
    result: Dict[str, str] = {}
    for item in split_outside_quotes(value[1:-1], ","):
        if not item.strip():
            continue
        if ":" not in item:
            raise ValueError(f"cannot parse inline map entry {item.strip()!r} in '{key}'")
        sub_key, sub_value = item.split(":", 1)
        sub_value = sub_value.strip()
        if sub_value[:1] in ("{", "["):
            raise ValueError(f"nested collections are not supported in inline map '{key}'")
        result[sub_key.strip()] = unquote(sub_value)
    return result


def unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def check_links(report: Report, path: Path, text: str) -> None:
    for match in LINK.finditer(text):
        target = match.group(1)
        if re.match(r"^[a-z]+:", target) or target.startswith("${"):
            continue
        if not (path.parent / target).resolve().exists():
            report.error(path, f"broken link: {target}")


def check_skills(report: Report) -> Tuple[Dict[str, Path], Dict[str, Path]]:
    skills_dir = ROOT / "skills"
    skill_files = sorted(skills_dir.glob("*/SKILL.md"))
    if not skill_files:
        report.error(skills_dir, "no skills found")
    defined_rules: Dict[str, Path] = {}
    listed_rules: Dict[str, Path] = {}
    for skill in skill_files:
        text = skill.read_text(encoding="utf-8")
        try:
            meta, body = split_frontmatter(text)
        except ValueError as err:
            report.error(skill, str(err))
            continue
        if meta is None:
            report.error(skill, "missing frontmatter")
            continue
        folder = skill.parent.name
        if meta.get("name") != folder:
            report.error(skill, f"name '{meta.get('name')}' must equal folder '{folder}'")
        description = str(meta.get("description", ""))
        if not description.startswith("Use when"):
            report.error(skill, "description must start with 'Use when'")
        if len(description) > DESCRIPTION_HARD_MAX:
            report.error(skill, f"description is {len(description)} chars (max {DESCRIPTION_HARD_MAX})")
        elif len(description) > DESCRIPTION_SOFT_MAX:
            report.warn(skill, f"description is {len(description)} chars (aim for under {DESCRIPTION_SOFT_MAX})")
        body_lines = len(body.splitlines())
        if body_lines > SKILL_BODY_MAX_LINES:
            report.error(skill, f"body is {body_lines} lines (max {SKILL_BODY_MAX_LINES})")
        # Commands take arguments; most are user-only, but review and harden may also start on request.
        is_command = str(meta.get("disable-model-invocation", "false")) == "true" or "argument-hint" in meta
        if not is_command:
            for section in DISCIPLINE_SECTIONS:
                if f"\n{section}\n" not in f"\n{body}" and f"\n{section} " not in f"\n{body}":
                    report.error(skill, f"missing section '{section}'")
            for match in RULE_LINE.finditer(body.split("## Rules", 1)[-1].split("\n## ", 1)[0]):
                listed_rules.setdefault(match.group(1), skill)
        check_links(report, skill, text)
        for ref in sorted((skill.parent / "references").glob("*.md")):
            ref_text = ref.read_text(encoding="utf-8")
            check_links(report, ref, ref_text)
            if len(ref_text.splitlines()) > 100 and "Contents" not in ref_text[:3000]:
                report.warn(ref, "over 100 lines without a Contents list")
            if folder.endswith("-standards") and "Last verified:" not in ref_text[:600]:
                report.error(ref, "language reference must start with 'Last verified: YYYY-MM-DD'")
            for match in RULE_HEADING.finditer(ref_text):
                rule_id = match.group(1)
                if rule_id in defined_rules:
                    report.error(ref, f"rule {rule_id} already defined in {defined_rules[rule_id].relative_to(ROOT)}")
                defined_rules[rule_id] = ref
        for nested in (skill.parent / "references").glob("*/**/*.md"):
            report.error(nested, "references must be one level deep")
    for rule_id, skill in sorted(listed_rules.items()):
        if rule_id not in defined_rules:
            report.error(skill, f"rule {rule_id} is listed but has no full entry in any references/*.md")
    if not defined_rules:
        report.error(skills_dir, "no rule entries found")
    return defined_rules, listed_rules


def check_rule_entries(report: Report, defined: Dict[str, Path]) -> None:
    for rule_id, path in defined.items():
        text = path.read_text(encoding="utf-8")
        start = text.find(f"### {rule_id} ")
        nxt = text.find("\n### ", start + 4)
        entry = text[start : nxt if nxt != -1 else len(text)]
        for label in ("**Why:**", "**Enforced by:**", "**Doesn't apply when:**", "**Source:**"):
            if label not in entry:
                report.error(path, f"{rule_id} is missing {label}")


def check_agents(report: Report) -> List[str]:
    agent_files = sorted((ROOT / "agents").glob("*.md"))
    if not agent_files:
        report.error(ROOT / "agents", "no agents found")
    names = []
    for agent in agent_files:
        text = agent.read_text(encoding="utf-8")
        try:
            meta, body = split_frontmatter(text)
        except ValueError as err:
            report.error(agent, str(err))
            continue
        if meta is None:
            report.error(agent, "missing frontmatter")
            continue
        if meta.get("name") != agent.stem:
            report.error(agent, f"name '{meta.get('name')}' must equal file name '{agent.stem}'")
        if not meta.get("description"):
            report.error(agent, "missing description")
        if PERSONA.search(body):
            report.error(agent, "persona fluff ('You are an elite ...'); describe the method instead")
        names.append(agent.stem)
    return names


def check_hooks(report: Report) -> None:
    hooks_file = ROOT / "hooks" / "hooks.json"
    data = json.loads(hooks_file.read_text(encoding="utf-8"))
    commands = [h.get("command", "") for groups in data.get("hooks", {}).values() for g in groups for h in g.get("hooks", [])]
    if not commands:
        report.error(hooks_file, "no hooks configured")
    for command in commands:
        match = re.search(r"hooks/scripts/([\w.]+)", command)
        if not match or not (ROOT / "hooks" / "scripts" / match.group(1)).is_file():
            report.error(hooks_file, f"hook command points at a missing script: {command}")
        if "${CLAUDE_PLUGIN_ROOT}" in command and '"${CLAUDE_PLUGIN_ROOT}' not in command:
            report.error(hooks_file, f"quote ${{CLAUDE_PLUGIN_ROOT}} in: {command}")
    for script in (ROOT / "hooks" / "scripts").glob("*.py"):
        imports = re.findall(r"^(?:from|import)\s+([\w.]+)", script.read_text(encoding="utf-8"), re.MULTILINE)
        stdlib = set(sys.stdlib_module_names) | {"_common", "__future__"}
        for name in imports:
            if name.split(".")[0] not in stdlib:
                report.error(script, f"non-stdlib import '{name}' (hooks must be stdlib only)")


def check_evals(report: Report) -> None:
    cases = sorted(p.parent for p in (ROOT / "evals").glob("*/prompt.md"))
    if not cases:
        report.error(ROOT / "evals", "no eval cases found")
    for case in cases:
        prompt = case / "prompt.md"
        try:
            meta, body = split_frontmatter(prompt.read_text(encoding="utf-8"))
        except ValueError as err:
            report.error(prompt, str(err))
            continue
        for key in (meta or {}):
            if key not in PROMPT_KEYS:
                report.error(prompt, f"unknown frontmatter key '{key}' (eval runner rejects it)")
        if not body.strip() or "TODO" in body[:200]:
            report.error(prompt, "empty or placeholder prompt")
        graders = sorted((case / "graders").glob("*.md"))
        if not graders:
            report.error(case, "no graders")
        parsed: List[Tuple[Path, Dict[str, object]]] = []
        for grader in graders:
            try:
                gmeta, gbody = split_frontmatter(grader.read_text(encoding="utf-8"))
            except ValueError as err:
                report.error(grader, str(err))
                continue
            gmeta = gmeta or {}
            parsed.append((grader, gmeta))
            gtype = gmeta.get("type")
            if gtype not in GRADER_TYPES:
                report.error(grader, f"unknown grader type '{gtype}'")
            if gtype == "llm" and len(gbody.strip()) < 40:
                report.error(grader, "llm grader needs real criteria")
            if gtype == "regex" and re.search(r"\(\?[aimsux]+[):]", str(gmeta.get("pattern", ""))):
                # The eval runner uses JavaScript regexes, which reject inline flag groups like (?i).
                report.error(grader, "regex grader uses an inline flag group; use the 'flags' key instead")
            check_grader_view(report, grader, gmeta)
        check_not_contains_has_witness(report, parsed)


def check_grader_view(report: Report, grader: Path, meta: Dict[str, object]) -> None:
    """Check what a regex or llm grader looks at (`target` / `focus`)."""
    gtype = meta.get("type")
    key = {"regex": "target", "llm": "focus"}.get(str(gtype))
    if key is None:
        return
    if gtype == "llm" and key not in meta:
        # Without a focus the judge sees only the final message; make the choice explicit.
        report.error(grader, "llm grader must set 'focus' (last_message, trace, or { source: file, path: ... })")
    view = meta.get(key, "last_message")
    if isinstance(view, dict):
        if view.get("source") != "file" or not view.get("path"):
            report.error(grader, f"'{key}' map must be {{ source: file, path: <path> }}")
    elif view not in GRADER_VIEWS:
        report.error(grader, f"unknown {key} '{view}'")
    if gtype == "llm" and view == "trace":
        # An llm judge sees only the first and last 12 trace lines, and this plugin's hook events fill them,
        # which biases the with-plugin arm. Judge the final message, and check ordering with tool_order.
        report.error(grader, "llm grader on 'focus: trace' is biased by hook events; use last_message plus tool_order")
    if gtype == "regex" and view == "files" and not FILE_LIST_PATTERN.search(str(meta.get("pattern", ""))):
        # `files` is the list of created paths, not their contents: a code pattern never matches there.
        report.error(grader, "regex on 'target: files' searches created paths, not contents; "
                             "use target: { source: file, path: <path> }")


def check_not_contains_has_witness(report: Report, graders: List[Tuple[Path, Dict[str, object]]]) -> None:
    """A not_contains regex on a file passes vacuously if the file is never written; require a witness."""
    witnessed = set()
    for _, meta in graders:
        target = meta.get("target")
        if meta.get("type") == "file_exists" and str(meta.get("exists", "true")) == "true":
            witnessed.add(str(meta.get("path")))
        elif meta.get("type") == "regex" and isinstance(target, dict) and meta.get("match", "contains") != "not_contains":
            witnessed.add(str(target.get("path")))
    for grader, meta in graders:
        target = meta.get("target")
        if meta.get("type") == "regex" and meta.get("match") == "not_contains" and isinstance(target, dict):
            path = str(target.get("path"))
            if not any(fnmatch.fnmatch(path, glob) for glob in witnessed):
                report.error(grader, f"not_contains on '{path}' needs a file_exists or contains grader for that file")


def check_manifest_and_core(report: Report) -> None:
    manifest = ROOT / ".claude-plugin" / "plugin.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if not SEMVER.match(str(data.get("version", ""))):
        report.error(manifest, "version must be semver")
    core = ROOT / "core" / "CORE.md"
    lines = len(core.read_text(encoding="utf-8").splitlines())
    if lines > CORE_MAX_LINES:
        report.error(core, f"{lines} lines (max {CORE_MAX_LINES})")
    changelog = ROOT / "CHANGELOG.md"
    if changelog.is_file() and f"[{data.get('version')}]" not in changelog.read_text(encoding="utf-8"):
        report.error(changelog, f"no entry for version {data.get('version')}")


def check_readme(report: Report, agents: List[str]) -> None:
    readme = ROOT / "README.md"
    if not readme.is_file():
        report.error(ROOT, "README.md missing")
        return
    text = readme.read_text(encoding="utf-8")
    for skill in sorted(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")):
        if f"`{skill}`" not in text and f":{skill}`" not in text:
            report.error(readme, f"does not mention skill `{skill}`")
    for agent in agents:
        if agent not in text:
            report.error(readme, f"does not mention agent `{agent}`")


def check_leaks(report: Report) -> None:
    private_terms_file = ROOT / "tools" / "private-terms.txt"  # gitignored; one term per line
    private = [t.strip().lower() for t in private_terms_file.read_text().splitlines() if t.strip()] if private_terms_file.is_file() else []
    shipped = [p for p in ROOT.rglob("*") if p.is_file() and not any(
        part in (".git", "research", "results", "__pycache__") for part in p.relative_to(ROOT).parts
    ) and p.suffix in (".md", ".py", ".json", ".toml", ".ini", ".txt", ".props", ".cs", ".yml", ".yaml", ".editorconfig", "")]
    if not shipped:
        report.error(ROOT, "no files scanned for leaks")
    for path in shipped:
        if path == private_terms_file:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if HOME_PATH.search(text) and path != Path(__file__).resolve():
            report.error(path, "hard-coded home directory path")
        lowered = text.lower()
        for term in private:
            if term in lowered:
                report.error(path, f"private term '{term}' found")


def main() -> int:
    report = Report()
    check_manifest_and_core(report)
    defined, _ = check_skills(report)
    check_rule_entries(report, defined)
    agents = check_agents(report)
    check_hooks(report)
    check_evals(report)
    check_readme(report, agents)
    check_leaks(report)
    for warning in report.warnings:
        print(f"warning: {warning}")
    for error in report.errors:
        print(f"error: {error}")
    print(f"\n{len(defined)} rules, {len(agents)} agents checked. {len(report.errors)} errors, {len(report.warnings)} warnings.")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
