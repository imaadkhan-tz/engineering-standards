#!/usr/bin/env python3
"""Repository validator: `make check`.

Checks what Claude Code's own `claude plugin validate` does not: the house format for skills,
agents and rules (including a checkable source and a Bad / good entry), link integrity, rule-ID
uniqueness and citations, eval case shape and grader claims, snippet anchors and their tests,
drift between the references and the templates, and leaks such as hard-coded home paths, private
terms or employer-origin phrases. Standard library only.

Every check that iterates over a set of items fails if the set is empty: a validator that
inspects nothing must not report success.
"""

from __future__ import annotations

import configparser
import fnmatch
import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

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
LAST_VERIFIED = re.compile(r"Last verified:\s*(\S+?)[.,;]?(?:\s|$)")
# A rule entry's labels, at the start of a line outside code fences.
ENTRY_LABEL = re.compile(r"^\*\*([A-Z][A-Za-z /']*):\*\*\s*(.*)$")
# A source is public and checkable: a link, a named book (italic title) or a named standard.
# Anything else must say it is house policy and why: `**Source:** House policy — <reason>`.
SOURCE_URL = re.compile(r"https?://\S")
SOURCE_BOOK = re.compile(r"(?<![*\w])\*(?!\*)[A-Z][^*\n]{2,}?\*(?![*\w])|(?<![_\w])_[A-Z][^_\n]{2,}?_(?![_\w])")
SOURCE_STANDARD = re.compile(r"\b(?:RFC\s?\d+|PEP\s?\d+|OWASP|CWE-\d+|NIST|ISO(?:/IEC)?\s?\d+|ECMA-\d+|FIPS\s?\d+|IETF|W3C)\b")
HOUSE_POLICY = re.compile(r"^House policy\s*[—–-]+\s*\S")
NOT_APPLICABLE = re.compile(r"^n/a\b", re.IGNORECASE)
NOT_APPLICABLE_WITH_REASON = re.compile(r"^n/a\s*[—–-]+\s*\S", re.IGNORECASE)
EXPERIENCE_SOURCE = re.compile(r"(?i)\b(?:field|house|team|our|personal|production)\s+experience\b|\bin\s+our\s+experience\b")
# Phrases that point at an employer's private code. They have no place in a public repository; cite a public
# source or say "house policy". Employer and product names belong in the gitignored tools/private-terms.txt.
BANNED_PHRASES = ("internal codebase", "internal code base", "production repositories", "field experience")
# "DATA-1 to DATA-8", "TST-1..8", "SEC-1 – SEC-13": a claimed span of rule IDs (may wrap a line).
RULE_RANGE = re.compile(r"\b([A-Z]{2,5})-(\d+)\s*(?:\.\.\.?|–|—|\bto\b|\bthrough\b)\s*(?:\1-)?(\d+)\b")
RULE_ID = re.compile(r"(?<![\w-])([A-Z]{2,5})-(\d+)(?![\w-])")
USER_ONLY = re.compile(r"(?i)\buser[- ]only\b")
TOOL_ORDER_TEXT = re.compile(r"(?i)\btool[ _]order\b|\border of (?:the )?tool calls\b")
SNIPPET_TEST_REF = re.compile(r"""\b(?:load|code)\(\s*["']([^"']+)["']""")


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
            check_last_verified(report, ref, ref_text, required=folder.endswith("-standards"))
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


def check_last_verified(report: Report, ref: Path, text: str, required: bool) -> None:
    """`Last verified: YYYY-MM-DD` near the top must be a real date, not in the future."""
    match = LAST_VERIFIED.search(text[:600])
    if match is None:
        if required:
            report.error(ref, "language reference must start with 'Last verified: YYYY-MM-DD'")
        return
    try:
        verified = date.fromisoformat(match.group(1))
    except ValueError:
        report.error(ref, f"'Last verified: {match.group(1)}' is not a YYYY-MM-DD date")
        return
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", match.group(1)):
        report.error(ref, f"'Last verified: {match.group(1)}' must be written YYYY-MM-DD")
    elif verified > date.today():
        report.error(ref, f"'Last verified: {verified}' is in the future")


def rule_entry(text: str, rule_id: str) -> str:
    """The text of one rule entry: from its heading to the next ### or ## heading."""
    start = text.find(f"### {rule_id} ")
    ends = [i for i in (text.find("\n### ", start + 4), text.find("\n## ", start + 4)) if i != -1]
    return text[start : min(ends) if ends else len(text)]


def entry_labels(entry: str) -> Dict[str, str]:
    """Map each `**Label:**` in a rule entry to its content, up to the next label or `---`.

    Labels inside code fences are ignored. A repeated label keeps its first occurrence."""
    labels: Dict[str, str] = {}
    current: Optional[str] = None
    in_fence = False
    for line in entry.splitlines()[1:]:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else ENTRY_LABEL.match(line)
        if match:
            current = match.group(1)
            if current in labels:
                current = None
                continue
            labels[current] = match.group(2)
        elif not in_fence and line.strip() == "---":
            current = None
        elif current is not None:
            labels[current] += "\n" + line
    return {label: content.strip() for label, content in labels.items()}


def source_problem(source: str) -> Optional[str]:
    """Why a rule's **Source:** is not acceptable, or None."""
    if not source:
        return "has an empty **Source:**"
    if HOUSE_POLICY.match(source):
        return None
    if NOT_APPLICABLE.match(source) or source.lower().startswith("house policy"):
        return "**Source:** is not a source; write 'House policy — <reason>' if no public source exists"
    if EXPERIENCE_SOURCE.search(source):
        return ("**Source:** cites experience, which a reader cannot check; link a public source or "
                "label it 'House policy — <reason>'")
    if not (SOURCE_URL.search(source) or SOURCE_BOOK.search(source) or SOURCE_STANDARD.search(source)):
        return ("**Source:** needs a link, a named book (*Title*) or a named standard (RFC, PEP, OWASP ...), "
                "or 'House policy — <reason>'")
    return None


def check_rule_entries(report: Report, defined: Dict[str, Path]) -> None:
    for rule_id, path in defined.items():
        entry = rule_entry(path.read_text(encoding="utf-8"), rule_id)
        labels = entry_labels(entry)
        for label in ("Why", "Bad / good", "Enforced by", "Doesn't apply when", "Source"):
            if label not in labels:
                hint = " (use '**Bad / good:** n/a — <reason>' for a rule with no code)" if label == "Bad / good" else ""
                report.error(path, f"{rule_id} is missing **{label}:**{hint}")
            elif not labels[label] and label != "Source":
                report.error(path, f"{rule_id} has an empty **{label}:**")
        bad_good = labels.get("Bad / good", "")
        if NOT_APPLICABLE.match(bad_good) and not NOT_APPLICABLE_WITH_REASON.match(bad_good):
            report.error(path, f"{rule_id}: '**Bad / good:** n/a' needs a reason: 'n/a — <why there is no code>'")
        if "Source" in labels:
            problem = source_problem(labels["Source"])
            if problem:
                report.error(path, f"{rule_id} {problem}")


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
    skills = skill_metadata()
    cases = sorted(p.parent for p in (ROOT / "evals").glob("*/prompt.md"))
    if not cases:
        report.error(ROOT / "evals", "no eval cases found")
    tagged: Set[str] = set()
    for case in cases:
        try:
            case_meta, _ = split_frontmatter((case / "prompt.md").read_text(encoding="utf-8"))
        except ValueError:
            continue
        tags = (case_meta or {}).get("tags")
        if isinstance(tags, list):
            tagged.update(str(tag) for tag in tags)
    for name, meta in sorted(skills.items()):
        # docs/comparison.md promises a near-miss case for every skill the model can start on its own.
        if str(meta.get("disable-model-invocation", "false")) != "true" and name not in tagged:
            report.error(ROOT / "skills" / name / "SKILL.md", f"no eval case is tagged '{name}'; add one under evals/")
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
        bodies: Dict[Path, str] = {prompt: body}
        for grader in graders:
            try:
                gmeta, gbody = split_frontmatter(grader.read_text(encoding="utf-8"))
            except ValueError as err:
                report.error(grader, str(err))
                continue
            gmeta = gmeta or {}
            parsed.append((grader, gmeta))
            bodies[grader] = gbody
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
        check_grader_claims(report, meta or {}, parsed, bodies, skills)


def skill_metadata() -> Dict[str, Dict[str, object]]:
    """Frontmatter of every skill, by name (skills whose frontmatter does not parse are left out)."""
    result: Dict[str, Dict[str, object]] = {}
    for skill in sorted((ROOT / "skills").glob("*/SKILL.md")):
        try:
            meta, _ = split_frontmatter(skill.read_text(encoding="utf-8"))
        except ValueError:
            continue
        result[skill.parent.name] = meta or {}
    return result


def skills_matched(pattern: str, skill_names: List[str]) -> Optional[List[str]]:
    """The skills whose Skill-tool input a tool_used `input_match` accepts, or None if Python can't compile it."""
    try:
        regex = re.compile(pattern)
    except re.error:
        return None
    return [name for name in skill_names
            if any(regex.search(json.dumps({"skill": s})) for s in (name, f"standards:{name}"))]


def check_grader_claims(report: Report, prompt_meta: Dict[str, object], graders: List[Tuple[Path, Dict[str, object]]],
                        bodies: Dict[Path, str], skills: Dict[str, Dict[str, object]]) -> None:
    """Grader prose and skill checks must match what the case and the skills actually do."""
    tags = [str(tag) for tag in prompt_meta.get("tags", [])] if isinstance(prompt_meta.get("tags"), list) else []
    has_tool_order = any(meta.get("type") == "tool_order" for _, meta in graders)
    for path, body in bodies.items():
        if TOOL_ORDER_TEXT.search(body) and not has_tool_order:
            report.error(path, "mentions a tool-order check, but the case has no tool_order grader")
        if USER_ONLY.search(body):
            named = set(re.findall(r"/(?:standards:)?([a-z][a-z-]+)", body)) | set(tags)
            named = {name for name in named if name in skills}
            if not named or any(str(skills[name].get("disable-model-invocation", "false")) != "true" for name in named):
                report.error(path, "says a command is user-only, but the skill it names has no "
                                   "'disable-model-invocation: true'; grade whether the skill ran instead")
    for grader, meta in graders:
        if meta.get("type") != "tool_used" or meta.get("tool") != "Skill" or "input_match" not in meta:
            continue
        matched = skills_matched(str(meta["input_match"]), sorted(skills))
        if matched is None:
            report.warn(grader, "could not compile input_match with Python's re; skill names not checked")
        elif len(matched) != 1:
            report.error(grader, f"a Skill check must accept exactly one skill; this one accepts {matched or 'none'}")
        elif tags and matched[0] not in tags:
            report.error(grader, f"checks skill '{matched[0]}', which is not in the case's tags {tags}")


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


def load_snippet_helper(report: Report):
    """Import tests/snippets/snippets.py by path (it is stdlib only), or report why not."""
    helper = ROOT / "tests" / "snippets" / "snippets.py"
    if not helper.is_file():
        report.error(helper.parent, "snippets.py is missing; snippet anchors cannot be checked")
        return None
    spec = importlib.util.spec_from_file_location("_snippets_helper", helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]  # spec_from_file_location on a .py path always has a loader
    return module


def check_snippets(report: Report) -> None:
    """Every `<!-- snippet: id -->` anchor is well formed, unique, and executed by some tests/snippets/test_*.py."""
    helper = load_snippet_helper(report)
    if helper is None:
        return
    for md in sorted((ROOT / "skills").rglob("*.md")):
        in_fence = False
        for number, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
            if not in_fence and line.lstrip().startswith("<!-- snippet") and not helper.ANCHOR.match(line):
                report.error(md, f"line {number}: malformed snippet anchor {line.strip()!r} "
                                 "(want '<!-- snippet: lowercase-id -->' alone on the line before a fence)")
    try:
        snippets = helper.all_snippets()
    except ValueError as err:
        report.error(ROOT / "tests" / "snippets", f"snippet anchors: {err}")
        return
    if not snippets:
        report.error(ROOT / "skills", "no '<!-- snippet: id -->' anchors found; `make snippets` would run nothing")
    tests = {test: test.read_text(encoding="utf-8") for test in sorted((ROOT / "tests" / "snippets").glob("test_*.py"))}
    for sid, (md, _lang, _code) in sorted(snippets.items()):
        # Any quoted use counts, so ids passed through parametrize or a constant are seen too.
        if not any(re.search(rf"[\"']{re.escape(sid)}[\"']", source) for source in tests.values()):
            report.error(md, f"snippet '{sid}' is not executed by any tests/snippets/test_*.py "
                             f"(add a test that calls load(\"{sid}\") or code(\"{sid}\"))")
    for test, source in tests.items():
        for match in SNIPPET_TEST_REF.finditer(source):
            if match.group(1) not in snippets:
                report.error(test, f"loads snippet '{match.group(1)}', but no reference has "
                                   f"'<!-- snippet: {match.group(1)} -->'")


def rule_titles(defined: Dict[str, Path]) -> Dict[str, Tuple[str, str]]:
    """Rule ID -> (heading title, **Why:** text), for relevance checks."""
    result = {}
    for rule_id, path in defined.items():
        entry = rule_entry(path.read_text(encoding="utf-8"), rule_id)
        title = entry.splitlines()[0].split("·")[-1].strip() if entry else ""
        result[rule_id] = (title, entry_labels(entry).get("Why", ""))
    return result


def stems(text: str) -> Set[str]:
    stop = {"that", "this", "with", "from", "into", "only", "never", "every", "instead", "when", "your", "them",
            "they", "there", "their", "which", "would", "could", "should", "must", "does", "have", "than", "then"}
    return {w[:5] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in stop}


def check_cited_rule_ids(report: Report, defined: Dict[str, Path]) -> None:
    """Rule IDs cited in hooks, agents, skills, docs and templates must exist.

    A hook message is also expected to share a word with the rule it cites (a warning, since it is a heuristic)."""
    prefixes = {rule_id.split("-")[0] for rule_id in defined}
    titles = rule_titles(defined)
    files = (sorted((ROOT / "hooks" / "scripts").glob("*.py")) + sorted((ROOT / "agents").glob("*.md"))
             + sorted((ROOT / "skills").rglob("*.md")) + sorted((ROOT / "docs").glob("*.md"))
             + [ROOT / "README.md", ROOT / "core" / "CORE.md"]
             + sorted(p for p in (ROOT / "templates").rglob("*") if p.is_file()))
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for match in RULE_ID.finditer(line):
                rule_id = f"{match.group(1)}-{match.group(2)}"
                if match.group(1) not in prefixes:
                    continue
                if rule_id not in defined:
                    report.error(path, f"line {number}: cites {rule_id}, which does not exist")
                elif path.suffix == ".py" and path.parent.name == "scripts":
                    title, why = titles[rule_id]
                    if not stems(RULE_ID.sub("", line)) & stems(f"{title} {why}"):
                        report.warn(path, f"line {number}: the message citing {rule_id} shares no words with that "
                                          f"rule's title or Why ('{title[:60]}'); is it the right rule?")


def check_rule_ranges(report: Report, defined: Dict[str, Path]) -> None:
    """A span like "DATA-1 to DATA-8" must name rules that exist; a span from 1 must reach the last rule.

    On a line that links to a references file, every rule in the span must be defined in that file."""
    highest: Dict[str, int] = {}
    for rule_id in defined:
        prefix, number = rule_id.split("-")
        highest[prefix] = max(highest.get(prefix, 0), int(number))
    files = (sorted((ROOT / "agents").glob("*.md")) + sorted((ROOT / "skills").glob("*/SKILL.md"))
             + sorted((ROOT / "docs").glob("*.md")) + [ROOT / "README.md", ROOT / "core" / "CORE.md"])
    for path in files:
        text = path.read_text(encoding="utf-8")
        for match in RULE_RANGE.finditer(text):
            prefix, first, last = match.group(1), int(match.group(2)), int(match.group(3))
            if prefix not in highest or first >= last:
                continue
            span = f"{prefix}-{first}..{last}"
            line_start = text.rfind("\n", 0, match.start()) + 1
            line_end = text.find("\n", match.end())
            line = text[line_start : line_end if line_end != -1 else len(text)]
            missing = [f"{prefix}-{n}" for n in range(first, last + 1) if f"{prefix}-{n}" not in defined]
            if missing:
                report.error(path, f"rule range {span} names rules that do not exist: {', '.join(missing)}")
                continue
            linked = re.search(r"\]\((references/[\w.-]+\.md)\)", line)
            if linked:
                target = (path.parent / linked.group(1)).resolve()
                elsewhere = [f"{prefix}-{n}" for n in range(first, last + 1) if defined[f"{prefix}-{n}"].resolve() != target]
                if elsewhere:
                    report.error(path, f"rule range {span} is linked to {linked.group(1)}, but "
                                       f"{', '.join(elsewhere)} {'is' if len(elsewhere) == 1 else 'are'} defined in another file")
            elif first == 1 and last < highest[prefix]:
                report.error(path, f"rule range {span} stops short: {prefix}-{highest[prefix]} exists. "
                                   f"Update the range or write 'the {prefix} rules'")


def check_banned_phrases(report: Report) -> None:
    """Wording that points at an employer's private code, or cites unverifiable experience."""
    for path in tracked_text_files():
        if path == Path(__file__).resolve():
            continue
        try:
            lowered = path.read_text(encoding="utf-8").lower()
        except UnicodeDecodeError:
            continue
        for phrase in BANNED_PHRASES:
            if phrase in lowered:
                report.error(path, f"banned phrase '{phrase}': cite a public source, or say 'house policy' and why")


def check_template_drift(report: Report) -> None:
    """What the references say the templates set must be in the templates."""
    baseline = ROOT / "skills" / "dotnet-standards" / "references" / "build-baseline.md"
    editorconfig = ROOT / "templates" / "dotnet" / ".editorconfig"
    text = baseline.read_text(encoding="utf-8")
    section = re.search(r"^## Analyzer rule IDs worth gating on\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if section is None:
        report.error(baseline, "section '## Analyzer rule IDs worth gating on' not found; "
                               "update check_template_drift in tools/validate.py to match the new layout")
    else:
        configured = set(re.findall(r"^\s*dotnet_diagnostic\.(\w+)\.severity\s*=", editorconfig.read_text(encoding="utf-8"), re.MULTILINE))
        ids = [i for row in re.findall(r"^\|\s*([A-Z]{2,}\d+(?:\s*,\s*[A-Z]{2,}\d+)*)\s*\|", section.group(1), re.MULTILINE)
               for i in re.split(r"\s*,\s*", row)]
        if not ids:
            report.error(baseline, "no analyzer IDs found in the gating table")
        for diagnostic in ids:
            if diagnostic not in configured:
                report.error(editorconfig, f"{diagnostic} is in build-baseline.md's gating table (\"the template "
                                           f".editorconfig sets these\") but has no dotnet_diagnostic line here")
    ini_path = ROOT / "templates" / "python" / "importlinter.ini"
    ini = configparser.ConfigParser()
    ini.read(ini_path, encoding="utf-8")
    forbidden = {m.strip() for name in ini.sections() if ini.get(name, "type", fallback="") == "forbidden"
                 for m in ini.get(name, "forbidden_modules", fallback="").split()}
    if not forbidden:
        report.error(ini_path, "no forbidden_modules found in any forbidden contract")
    for md in sorted((ROOT / "skills").rglob("*.md")):
        for paragraph in md.read_text(encoding="utf-8").split("\n\n"):
            if "importlinter.ini" not in paragraph or not re.search(r"(?i)forbid|\bkeeps?\b.*\bout of\b", paragraph, re.DOTALL):
                continue
            for module in re.findall(r"`([a-z_][a-z0-9_]*)`", paragraph):
                if module not in forbidden:
                    report.error(ini_path, f"{md.relative_to(ROOT)} says the template forbids `{module}`, "
                                           "but no forbidden contract lists it")


def tracked_text_files() -> List[Path]:
    return [p for p in ROOT.rglob("*") if p.is_file() and not any(
        part in (".git", "research", "results", "__pycache__") for part in p.relative_to(ROOT).parts
    ) and p.suffix in (".md", ".py", ".json", ".toml", ".ini", ".txt", ".props", ".cs", ".yml", ".yaml", ".editorconfig", "")]


def check_settings_template(report: Report) -> None:
    """templates/claude/settings.json: rules well formed, `!` carve-outs after what they carve, safe allows."""
    path = ROOT / "templates" / "claude" / "settings.json"
    if not path.is_file():
        return
    try:
        permissions = json.loads(path.read_text(encoding="utf-8")).get("permissions", {})
    except ValueError as err:
        report.error(path, f"not JSON: {err}")
        return
    for name in ("deny", "ask", "allow"):
        rules = permissions.get(name, [])
        if len(rules) != len(set(rules)):
            report.error(path, f"duplicate rules in {name}")
        for index, rule in enumerate(rules):
            match = re.fullmatch(r"([A-Za-z]+)(?:\((.+)\))?", str(rule))
            if not match:
                report.error(path, f"{name} rule is not Tool or Tool(pattern): {rule}")
                continue
            tool, pattern = match.group(1), match.group(2) or ""
            if pattern.startswith("!") and not any(earlier.startswith(f"{tool}(") and "(!" not in earlier
                                                   for earlier in rules[:index]):
                report.error(path, f"{rule} carves nothing out: put it after the {tool} rules it narrows")
            if name == "allow" and tool in ("Bash", "PowerShell") and "*" in pattern.rstrip("*").rstrip(":"):
                report.error(path, f"allow rule {rule} has a * before the rest of the command, so options slip in there")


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
    shipped = tracked_text_files()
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
    check_settings_template(report)
    check_evals(report)
    check_readme(report, agents)
    check_leaks(report)
    check_banned_phrases(report)
    check_snippets(report)
    check_cited_rule_ids(report, defined)
    check_rule_ranges(report, defined)
    check_template_drift(report)
    for warning in report.warnings:
        print(f"warning: {warning}")
    for error in report.errors:
        print(f"error: {error}")
    print(f"\n{len(defined)} rules, {len(agents)} agents checked. {len(report.errors)} errors, {len(report.warnings)} warnings.")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
