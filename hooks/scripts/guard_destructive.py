#!/usr/bin/env python3
"""PreToolUse hook for Bash and PowerShell: require a human for commands that are hard to undo.

This adds a prompt on top of Claude Code's own permissions; it is not a sandbox. The command is
split into segments at newlines, `;`, `&&`, `||`, `|`, `&`, `$(` and (Bash only) backticks, and
each segment is checked on its own, so a safe command chained after a dangerous one cannot
vouch for it. Splitting ignores quotes on purpose: `bash -c "x; rm -rf /"` is split too, and a
false split costs at most one extra prompt.

A variable the command itself sets to a literal path (`S=/tmp/x; rm -rf $S`) is checked as that path;
any other variable in a delete still asks.

On Windows, Claude routes shell commands through the PowerShell tool when it is enabled, and
without Git Bash there is no Bash tool at all, so PowerShell commands get the same checks plus
the PowerShell forms of a recursive delete, download-and-run and elevation.
"""

from __future__ import annotations

import re
import shlex
from typing import AbstractSet, Any, Dict, List, Set, Tuple

from _common import hook_mode, load_config, pre_tool_decision, project_root, run_hook

SEGMENT_SPLIT = re.compile(r"\n|&&|\|\||\|&|;|\||(?<![<>])&(?!>)|\$\(|`")
# In PowerShell a backtick escapes the next character (and continues a line), so it is no separator.
PS_SEGMENT_SPLIT = re.compile(r"\n|&&|\|\||;|\||(?<![<>])&(?!>)|\$\(")
# SQL statements may span lines (`psql <<SQL`), so SQL rules see segments joined across newlines.
STATEMENT_SPLIT = re.compile(r"&&|\|\||\|&|;|\||(?<![<>])&(?!>)|\$\(|`")

# Prefixes that leave the next word in command position.
COMMAND_PREFIX = (
    r"^\s*(?:[({!]\s*|(?:then|do|else|time|nohup|exec|command|builtin|env)\s+|\w+=\S*\s+"
    r"|(?:ba|z|da)?sh\s+-c\s+[\"']?)*"
)

# Directories that are routinely regenerated, relative to the working directory; deleting them is
# not destructive. `bin` is not here: alone it is as often a scripts directory as build output.
DISPOSABLE = re.compile(
    r"^(?:\./)?(?:node_modules|dist|build|out|obj|\.venv|venv|__pycache__|\.pytest_cache|\.ruff_cache"
    r"|\.mypy_cache|\.tox|\.nox|coverage|htmlcov|\.coverage)/?$"
    # On macOS /tmp is a link to /private/tmp, and $TMPDIR is /var/folders/<xx>/<id>/T.
    r"|^(?:/private)?/(?:tmp|var/folders/[^/\s*]+/[^/\s*]+/T)/[^/\s*]\S*$|^\$\{?TMPDIR\}?/[^/\s*]\S*$"
)
DOTNET_BIN = re.compile(r"^(?:\./)?bin/?$")
DOTNET_OBJ = re.compile(r"^(?:\./)?obj/?$")

# `rm` in command position or after a path (`/bin/rm`), but not `--rm` or `git rm`.
RM = re.compile(r"(?:^|(?<=[\s\"'(/]))(?<!git )rm(?=\s|$)(?P<args>.*)")
REDIRECT = re.compile(r"^(?:\d*|&)(?:>>?|<)(?:&\d*)?$")
REDIRECT_WITH_TARGET = re.compile(r"^(?:\d*|&)(?:>>?|<)\S")
RECURSIVE_FLAG = re.compile(r"^(?:-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)$")

# `git` plus its global options (`-C dir`, `-c key=value`, `--git-dir=x`, `--no-pager`), so that
# `git -C repo push -f` is checked like `git push -f`.
GIT = r"\bgit(?:\s+(?:-[Cc]\s+\S+|--(?:git-dir|work-tree|namespace)\s+\S+|-[a-zA-Z]\b|--[\w-]+(?:=\S+)?))*\s+"

APPROVAL = re.compile(r"\b(approve|doctor)\.py\b.*--approve\b|engineering-standards/approved\.json")

RULES: List[Tuple[re.Pattern, str]] = [
    # Exactly `--force` (not `--force-with-lease` or `--force-if-includes`), a short-option cluster
    # holding f or d (`-f`, `-uf`, `-d`), a `+refspec`, `:branch`, `--delete`, `--mirror` or `--prune`.
    (re.compile(GIT + r"push\b.*\s(?:--force(?![\w-])|--mirror\b|--delete\b|--prune\b"
                r"|-[a-zA-Z]*[fd][a-zA-Z]*\b|\+\S|:[\w./-]+)"),
     "force-push or remote branch deletion rewrites shared history"),
    (re.compile(GIT + r"(commit|push|merge|rebase)\b.*\s--no-verify\b"), "--no-verify skips the repository's hooks"),
    (re.compile(GIT + r"reset\s+--hard\b"), "git reset --hard discards uncommitted work"),
    (re.compile(GIT + r"clean\s+-[a-zA-Z]*f"), "git clean -f deletes untracked files"),
    (re.compile(GIT + r"(checkout|restore)\s+(--\s+)?\.(\s|$)"), "discards all local changes"),
    (re.compile(GIT + r"branch\s+-D\b"), "force-deletes a branch"),
    (re.compile(r"\b(terraform|tofu)\s+(destroy|apply\s.*-auto-approve)"), "infrastructure change without review"),
    (re.compile(r"\bkubectl\s+delete\b"), "deletes cluster resources"),
    (re.compile(r"\bdotnet\s+ef\s+database\s+(drop|update)\b"), "changes a database directly instead of through the pipeline"),
    (re.compile(r"\balembic\s+downgrade\b"), "downgrades a database schema"),
    (re.compile(COMMAND_PREFIX + r"sudo\b"), "runs with elevated privileges"),
    # `xargs rm` deletes every path the pipeline lists, recursive or not (`git rm` is recoverable).
    (re.compile(r"\bxargs\b[^|]*?(?<!git)\s(?:\S*/)?rm(?=\s|$)"), "bulk delete of every path the pipeline lists"),
]

SQL_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(DROP\s+(TABLE|DATABASE|SCHEMA)|TRUNCATE\s+(TABLE\s+)?[\w\"`\[])", re.IGNORECASE), "destructive SQL"),
    # The statement ends at the segment end (`;` splits segments) or at the closing quote of `-c '...'`.
    (re.compile(r"\bDELETE\s+FROM\s+(?:ONLY\s+)?[\w.\"`\[\]]+(?:(?!\bWHERE\b)[^'\"])*(?:['\"]|$)", re.IGNORECASE),
     "DELETE without a WHERE clause"),
]

# Checked against the whole command because the danger is the pipe itself.
WHOLE_COMMAND_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z)?sh\b"), "pipes a downloaded script into a shell"),
]


# PowerShell forms, matched case-insensitively. Remove-Item and its aliases with -Recurse (any
# unambiguous prefix, `-r` to `-Recurse`, or `-Recurse:$true`).
PS_REMOVE = re.compile(r"^\s*(?:&\s*)?(?:Remove-Item|ri|rm|del|erase|rd|rmdir)(?=\s|$)(?P<args>.*)", re.IGNORECASE)
PS_RECURSE = re.compile(r"^-r(?:e(?:c(?:u(?:r(?:s(?:e)?)?)?)?)?)?(?::\$true)?$", re.IGNORECASE)
PS_PATH_PARAMS = ("-path", "-literalpath", "-lp", "-pspath")
PS_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"(?:^|\s)(?:rd|rmdir|del|erase)\s+(?:/\w\s+)*/s\b", re.IGNORECASE), "recursive delete"),
    (re.compile(r"\bStart-Process\b.*\s-Verb\s+['\"]?RunAs\b", re.IGNORECASE), "runs with elevated privileges"),
    (re.compile(r"^\s*gsudo\b", re.IGNORECASE), "runs with elevated privileges"),
    (re.compile(r"\b(?:Format-Volume|Clear-Disk|Remove-Partition|Initialize-Disk)\b", re.IGNORECASE), "wipes a disk"),
]
PS_WHOLE_COMMAND_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:iwr|irm|curl|wget|Invoke-WebRequest|Invoke-RestMethod|DownloadString)\b.*\b(?:iex|Invoke-Expression)\b"
                r"|\b(?:iex|Invoke-Expression)\b.*\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod|DownloadString)\b",
                re.IGNORECASE), "runs a downloaded script"),
    (re.compile(r"\b(?:Get-ChildItem|gci|ls|dir)\b[^|\n]*\s-r\w*[^|\n]*\|\s*(?:%\s*\{\s*|ForEach-Object\s*\{\s*)?"
                r"(?:Remove-Item|ri|rm|del|erase)\b", re.IGNORECASE), "recursive delete"),
]
PS_TEMP = re.compile(r"^\$env:(?:TEMP|TMP)/[^/\s*]\S*$", re.IGNORECASE)

# `find` actions that delete. Cleaning only regenerated files (`-name '*.pyc'`), or searching only
# inside a regenerated directory (`find dist ...`), is not destructive.
FIND = re.compile(COMMAND_PREFIX + r"(?:\S*/)?find(?=\s)(?P<args>.*)")
DISPOSABLE_NAMES = frozenset({"*.pyc", "*.pyo", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".DS_Store"})


# Just enough shell to follow `S=/tmp/x; rm -rf $S`. Anything not understood here stays a variable,
# so the delete still asks. `skip` is text where the shell expands nothing, or (a here-document) text
# that is not a command; `stop` is an unbalanced quote or a backtick, where following ends.
SHELL_TOKEN = re.compile(
    r"(?P<comment>(?<!\S)#[^\n]*|\\\n)"
    r"|(?P<skip>'[^']*'|\\."
    r"|(?<!<)<<-?[ \t]*(?P<quote>['\"]?)(?P<end>[A-Za-z_]\w*)(?P=quote)[^\n]*(?:\n.*?)??(?:\n(?P=end)(?=\n|\Z)|\Z))"
    r"|(?P<separator>&&|\|\||\|&|[;\n|()]|(?<![<>])&(?!>))"
    r"|(?P<stop>['`]|\"(?!(?:[^\"\\]|\\.)*\"))"
    r"|(?P<text>\"(?:[^\"\\]|\\.)*\"|[^\\'\"`#<;&|()\n]+|.)",
    re.DOTALL,
)
VARIABLE = re.compile(r"(?<!\\)\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
# No spaces, globs or `$`: such a value is one word wherever the shell expands it.
LITERAL = r"[\w./@%+-]+"
ASSIGNMENT = re.compile(rf"([A-Za-z_]\w*)=[\"']?({LITERAL})[\"']?(?=\s|$)")
ONLY_ASSIGNMENTS = re.compile(
    rf"^\s*(?:export\s+)?(?:[A-Za-z_]\w*=(?:\"{LITERAL}\"|'{LITERAL}'|{LITERAL})(?:\s+|$))+$"
)
BLOCK_START = re.compile(r"^\s*(?:(?:!|time)\s+)*(?:if|for|while|until|case|select|function|\{)(?=\s|$)")


def follow_assignments(command: str, ignored: AbstractSet[str]) -> Tuple[str, List[str]]:
    """Expand variables that hold a literal; also return the name set by each assignment followed.

    Only an assignment certain to have run in this shell counts: outside parentheses, pipelines and
    background jobs, and before any if, loop or function. After `&&` it holds for the rest of that
    chain only. If `S` were unset, `rm -rf $S/*` would be `rm -rf /*`.
    """
    values: Dict[str, str] = {}
    chain_only: Set[str] = set()  # assigned after `&&`, so unset if the chain stopped early
    this_list: Set[str] = set()  # assigned since the last `;` or newline, so lost if `&` follows
    followed: List[str] = []
    out: List[str] = []
    statement, before, depth, straight_line = "", ";", 0, True

    def value_of(match: "re.Match[str]") -> str:
        return values.get(match.group(1) or match.group(2), match.group())

    def forget(names: Set[str]) -> None:
        for name in names:
            values.pop(name, None)
        names.clear()

    for token in SHELL_TOKEN.finditer(command):
        kind, text = token.lastgroup, token.group()
        if kind == "stop":
            out.append(command[token.start():])
            break
        if kind == "text":
            text = VARIABLE.sub(value_of, text)
        out.append(text)
        if kind == "comment":
            statement += " "
            continue
        if kind != "separator":
            statement += text
            continue
        if text == "\n" and not statement.strip() and before in ("&&", "||", "|", "|&"):
            continue  # the command goes on after a trailing `&&`
        straight_line = straight_line and not BLOCK_START.match(statement)
        runs_here = straight_line and depth == 0 and before in (";", "\n", "&&") and text not in ("|", "|&", "&", "(")
        if runs_here and ONLY_ASSIGNMENTS.match(statement):
            for name, value in ASSIGNMENT.findall(statement):
                if name in ignored:
                    continue
                values[name] = value
                followed.append(name)
                this_list.add(name)
                if before == "&&":
                    chain_only.add(name)
        if text in (";", "\n", "||"):
            forget(chain_only)
        if text == "&":
            forget(this_list)
        elif text in (";", "\n"):
            this_list.clear()
        depth += {"(": 1, ")": -1}.get(text, 0)
        statement, before = "", text
    return "".join(out), followed


def expand_literals(command: str) -> str:
    """Replace each variable the command sets to a literal path with that path.

    A name that also appears without `$` anywhere but in a followed assignment (`read S`, `for S in`,
    `S+=x`, a conditional `S=`) may hold something else, so it is left alone.
    """
    ignored: Set[str] = set()
    while True:
        text, followed = follow_assignments(command + "\n", ignored)
        uncertain = {
            name for name in followed
            if len(re.findall(rf"(?<![\w$-])(?<!\$\{{){name}(?!\w)", command)) != followed.count(name)
        }
        if not uncertain:
            return text
        ignored |= uncertain


def segments(command: str, splitter: "re.Pattern[str]" = SEGMENT_SPLIT) -> List[str]:
    return [part for part in splitter.split(command) if part.strip()]


def words(text: str) -> List[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def is_disposable(targets: List[str]) -> bool:
    """Every target is a regenerated directory, with no `..` that could climb out of it."""
    if not targets or any(".." in target.split("/") for target in targets):
        return False
    pairs_with_obj = any(DOTNET_OBJ.match(target) for target in targets)
    return all(DISPOSABLE.match(target) or (pairs_with_obj and DOTNET_BIN.match(target)) for target in targets)


def is_dangerous_rm(segment: str) -> bool:
    match = RM.search(segment)
    if not match:
        return False
    args: List[str] = []
    skip_next = False
    for word in words(match.group("args")):
        if skip_next:
            skip_next = False
        elif REDIRECT.match(word):
            skip_next = True  # `> log`: the next word is the redirect's file, not an rm target
        elif not REDIRECT_WITH_TARGET.match(word):
            args.append(word)
    flags = [word for word in args if word.startswith("-") and word != "--"]
    if not any(RECURSIVE_FLAG.match(flag) for flag in flags):
        return False
    starts_command = re.match(r"^\s*rm\s", segment) is not None
    targets = [word for word in args if not word.startswith("-")]
    return not (starts_command and is_disposable(targets))


def is_dangerous_find(segment: str) -> bool:
    match = FIND.search(segment)
    if not match:
        return False
    args = words(match.group("args"))
    deletes = "-delete" in args or any(
        flag in ("-exec", "-execdir") and index + 1 < len(args) and re.match(r"^(?:\S*/)?(?:rm|unlink|shred)$", args[index + 1])
        for index, flag in enumerate(args)
    )
    if not deletes:
        return False
    starts = []
    for word in args:
        if word.startswith("-") or word in ("(", "!", "\\("):
            break
        starts.append(word)
    names = [args[i + 1] for i, word in enumerate(args[:-1]) if word in ("-name", "-iname")]
    if starts and is_disposable(starts):
        return False
    return not (names and all(name in DISPOSABLE_NAMES for name in names))


def ps_words(text: str) -> List[str]:
    """Split PowerShell arguments: keep backslashes, drop quotes, split comma lists (`bin, obj`)."""
    try:
        lexer = shlex.shlex(text, posix=False)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        tokens = text.split()
    result: List[str] = []
    for token in tokens:
        for part in token.split(","):
            part = part.strip().strip("'\"")
            if part:
                result.append(part)
    return result


def is_dangerous_ps_remove(segment: str) -> bool:
    match = PS_REMOVE.match(segment)
    if not match:
        return False
    tokens = ps_words(match.group("args"))
    if not any(PS_RECURSE.match(token) for token in tokens):
        return False
    targets: List[str] = []
    take_next = False
    for token in tokens:
        if take_next:
            targets.append(token)
            take_next = False
        elif token.startswith("-"):
            take_next = token.lower() in PS_PATH_PARAMS
        else:
            targets.append(token)
    normalised = [target.replace("\\", "/") for target in targets]
    if normalised and all(PS_TEMP.match(target) for target in normalised):
        return False
    return not is_disposable(normalised)


def ps_matches(command: str) -> List[str]:
    """The PowerShell tool: shared rules on PowerShell segments, plus the PowerShell-only forms."""
    command = re.sub(r"`\r?\n", " ", command)  # a trailing backtick continues the line
    reasons: List[str] = []
    parts = segments(command, PS_SEGMENT_SPLIT)
    for pattern, reason in RULES + PS_RULES:
        if any(pattern.search(part) for part in parts) and reason not in reasons:
            reasons.append(reason)
    for pattern, reason in SQL_RULES:
        if any(pattern.search(part) for part in parts):
            reasons.append(reason)
    if any(is_dangerous_ps_remove(part) for part in parts) and "recursive delete" not in reasons:
        reasons.append("recursive delete")
    for pattern, reason in PS_WHOLE_COMMAND_RULES:
        if pattern.search(command) and reason not in reasons:
            reasons.append(reason)
    return reasons


def matches(command: str) -> List[str]:
    reasons: List[str] = []
    parts = segments(command)
    for pattern, reason in RULES:
        if any(pattern.search(part) for part in parts):
            reasons.append(reason)
    statements = segments(command, STATEMENT_SPLIT)
    for pattern, reason in SQL_RULES:
        if any(pattern.search(statement) for statement in statements):
            reasons.append(reason)
    parts = segments(expand_literals(command))
    # A `find` segment is judged as a whole, so `find . -name __pycache__ -exec rm -rf {} +` counts
    # as cleaning regenerated files rather than as a bare recursive rm.
    if any(not FIND.search(part) and is_dangerous_rm(part) for part in parts):
        reasons.append("recursive delete")
    if any(is_dangerous_find(part) for part in parts):
        reasons.append("find deletes the files it matches")
    for pattern, reason in WHOLE_COMMAND_RULES:
        if pattern.search(command):
            reasons.append(reason)
    return reasons


def main(event: Dict[str, Any]) -> int:
    tool = event.get("tool_name")
    if tool not in ("Bash", "PowerShell"):
        return 0
    config = load_config(project_root(event))
    mode = hook_mode(config, "guard_destructive")
    command = str((event.get("tool_input") or {}).get("command") or "")
    check = ps_matches if tool == "PowerShell" else matches
    reasons = check(command) if mode != "off" else []
    decision = "deny" if reasons and mode == "block" else "ask"
    # Approving repository commands is the user's decision, whatever mode the repo config sets.
    if APPROVAL.search(command):
        reasons.append("approves commands from the repository's config for the engineering-standards hooks, "
                       "which only the user should do after reading them")
    if reasons:
        reason = "Needs a human: " + "; ".join(reasons) + ". Confirm this is intended and reversible, or find a safer command."
        pre_tool_decision(decision, reason)
    return 0


if __name__ == "__main__":
    run_hook(main)
