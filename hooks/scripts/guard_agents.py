#!/usr/bin/env python3
"""PreToolUse hook: hold this plugin's own subagents to the write limits their files state.

The reviewers say they never modify the project, and adversarial-tester says it writes only in
test locations. Claude Code ignores `hooks` and `permissionMode` in a plugin agent's frontmatter,
so those limits hold only if a plugin-level hook checks the `agent_type` field Claude Code adds to
tool events inside a subagent. The main conversation and other plugins' agents are never affected.

The rule: inside any git work tree, this plugin's agents do not write. Two exceptions follow the
agent files: adversarial-tester may write test files, and test-auditor may copy test files into a
throwaway worktree under the temp directory for its revert check. Git commands that change a
repository are never exempt. Writes outside every git work tree stay allowed, because
finding-validator writes one-off repro scripts in the temp directory.

Like guard_destructive this reads command text, so it is a guardrail, not a sandbox: a script that
opens files itself is not seen, and a path that is only known when the command runs (a variable
set from `$(mktemp -d)`) is allowed.
"""

from __future__ import annotations

import os
import re
import shlex
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from _common import PLUGIN_ROOT, hook_mode, load_config, plugin_name, pre_tool_decision, project_root, run_hook

FILE_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")
SHELL_TOOLS = ("Bash", "PowerShell")
TEST_WRITER = "adversarial-tester"
REVERT_CHECKER = "test-auditor"

SEGMENT_SPLIT = re.compile(r"\n|&&|\|\||\|&|;|\||(?<![<>])&(?!>)")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$env:([A-Za-z_][A-Za-z0-9_]*)|\$([A-Za-z_][A-Za-z0-9_]*)",
                      re.IGNORECASE)
UNKNOWN = "\0"
NOT_FILES = re.compile(r"^(?:/dev/(?:null|stdout|stderr|tty|fd/\d+)|\$null|null|&?\d)$", re.IGNORECASE)
WRAPPERS = frozenset({"command", "builtin", "time", "nohup", "nice", "env", "exec", "sudo", "stdbuf", "noglob"})
RUNNERS = frozenset({"uv", "poetry", "pdm", "hatch", "pipenv", "rye"})
SHELLS = frozenset({"bash", "sh", "zsh", "dash"})

GIT_MUTATING = frozenset({"add", "am", "checkout", "cherry-pick", "clean", "commit", "merge", "mv", "pull", "push",
                          "rebase", "reset", "restore", "revert", "rm", "switch"})
GIT_APPLY_READ_ONLY = ("--check", "--stat", "--numstat", "--summary")
GIT_CONFIG_READS = ("--get", "--get-all", "--get-regexp", "--list", "-l", "get", "list")
GIT_REF_WRITES = {
    "branch": ("-d", "-D", "-m", "-M", "-c", "-C", "-f", "--delete", "--move", "--copy", "--force",
               "-u", "--set-upstream-to", "--unset-upstream"),
    "tag": ("-d", "-a", "-s", "-f", "-m", "--delete", "--annotate", "--sign", "--force"),
}
PATH_COMMANDS = frozenset({"rm", "rmdir", "unlink", "touch", "mkdir", "shred", "mv"})
MODE_FIRST_COMMANDS = frozenset({"chmod", "chown", "chgrp"})
DEST_COMMANDS = frozenset({"cp", "install", "ln", "rsync"})

PS_CMDLETS = {
    "set-content": "write", "sc": "write", "add-content": "write", "ac": "write", "out-file": "write",
    "clear-content": "write", "clc": "write", "new-item": "new", "ni": "new", "md": "new", "mkdir": "new",
    "remove-item": "write", "ri": "write", "rm": "write", "del": "write", "erase": "write", "rd": "write",
    "rmdir": "write", "move-item": "move", "mi": "move", "mv": "move", "move": "move",
    "copy-item": "copy", "cpi": "copy", "cp": "copy", "copy": "copy", "rename-item": "write", "rni": "write",
    "ren": "write",
}
PS_PATH_PARAMS = ("-path", "-literalpath", "-lp", "-pspath", "-filepath")
PS_VALUE_PARAMS = ("-value", "-encoding", "-itemtype", "-type", "-filter", "-include", "-exclude", "-inputobject",
                   "-width", "-delimiter", "-stream", "-newname", "-credential")

TEST_DIRS = frozenset({"test", "tests", "__tests__"})
DOTNET_TEST_SUFFIXES = (".tests", ".test", ".unittests", ".integrationtests", ".functionaltests", ".specs")
DOTNET_TEST_REFERENCE = re.compile(r"xunit|nunit|mstest|Microsoft\.NET\.Test\.Sdk", re.IGNORECASE)


# --- Which agent is this? ----------------------------------------------------------------------


def own_agent(agent_type: str) -> Optional[str]:
    """The bare agent name when `agent_type` is one of this plugin's agents (`standards:x`), else None."""
    prefix = plugin_name() + ":"
    if not agent_type.startswith(prefix):
        return None
    name = agent_type[len(prefix):]
    return name if (PLUGIN_ROOT / "agents" / f"{name}.md").is_file() else None


# --- Where does a path live? -------------------------------------------------------------------


def work_tree_top(path: Path) -> Optional[Path]:
    """The git work tree containing `path` (which may not exist yet), or None."""
    current = Path(os.path.abspath(str(path)))
    for directory in (current, *current.parents):
        if (directory / ".git").exists():
            return directory
    return None


def is_test_path(path: Path, top: Path) -> bool:
    try:
        parts = Path(os.path.abspath(str(path))).relative_to(top).parts
    except ValueError:
        return False
    if not parts:
        return False
    names = [part.lower() for part in parts]  # the last part may itself be the test directory
    if any(part in TEST_DIRS or part.endswith(DOTNET_TEST_SUFFIXES) for part in names):
        return True
    if re.match(r"^test_.*\.py$|^.*_test\.py$", parts[-1]):
        return True
    return references_test_framework(Path(os.path.abspath(str(path))).parent, top)


def references_test_framework(directory: Path, top: Path) -> bool:
    """True when the nearest .csproj between `directory` and `top` references a test framework."""
    for current in (directory, *directory.parents):
        try:
            projects = sorted(current.glob("*.csproj")) if current.is_dir() else []
        except OSError:
            projects = []
        if projects:
            try:
                return any(DOTNET_TEST_REFERENCE.search(p.read_text(encoding="utf-8", errors="replace")) for p in projects)
            except OSError:
                return False
        if current == top:
            return False
    return False


# --- What does a shell command write? ------------------------------------------------------------


def strip_heredocs(command: str) -> str:
    """Drop here-document bodies: their text is file content, not commands."""
    kept: List[str] = []
    terminator: Optional[str] = None
    for line in command.split("\n"):
        if terminator is not None:
            if line.strip() == terminator:
                terminator = None
            continue
        kept.append(line)
        match = HEREDOC.search(line)
        if match:
            terminator = match.group(2)
    return "\n".join(kept)


def segments(command: str, powershell: bool) -> List[List[str]]:
    """Split a command line into simple commands, each a list of words with redirections kept."""
    if powershell:
        command = re.sub(r"`\r?\n", " ", command)
    else:
        command = command.replace("\\\n", " ")
    command = strip_heredocs(command)
    try:
        lexer = shlex.shlex(command, posix=not powershell, punctuation_chars=";<>|&\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes: fall back to a rough split
        return [part.split() for part in SEGMENT_SPLIT.split(command)]
    if powershell:
        tokens = [token[1:-1] if len(token) > 1 and token[0] == token[-1] and token[0] in "'\"" else token
                  for token in tokens]
    result: List[List[str]] = [[]]
    for token in tokens:
        if token and set(token) <= set(";|&\n") and token not in ("&>", "&>>"):
            result.append([])
        else:
            result[-1].append(token)
    for words in result:
        if words and words[0].startswith("(") and words[0] != "(":
            words[0] = words[0].lstrip("(")
        while words and words[-1] in (")", "}"):
            words.pop()
        if words and words[-1].endswith(")") and words[-1].count("(") < words[-1].count(")"):
            words[-1] = words[-1][:-1]
    return [words for words in result if words]


def split_redirects(tokens: List[str]) -> Tuple[List[str], List[str]]:
    """(words without redirections, files the redirections write)."""
    words: List[str] = []
    targets: List[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token and set(token) <= set("<>&|") and ("<" in token or ">" in token):
            if words and (words[-1].isdigit() or words[-1] == "*"):
                words.pop()  # the `2` of `2>err`, the `*` of PowerShell's `*>`
            if ">" in token and token not in (">&", "<>") and index + 1 < len(tokens):
                if not NOT_FILES.match(tokens[index + 1]):
                    targets.append(tokens[index + 1])
            index += 2
            continue
        words.append(token)
        index += 1
    return words, targets


def command_words(words: List[str]) -> List[str]:
    """Drop leading assignments and wrappers so words[0] is the program that runs."""
    index = 0
    while index < len(words):
        word = words[index]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", word):
            index += 1
        elif word in WRAPPERS:
            index += 1
            while index < len(words) and words[index].startswith("-"):
                index += 1
        elif word == "timeout":
            index += 2
        else:
            break
    rest = words[index:]
    if len(rest) >= 2 and rest[0] in RUNNERS and rest[1] in ("run", "exec"):
        rest = rest[2:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
    if len(rest) >= 3 and re.match(r"^python[\d.]*$", Path(rest[0]).name) and rest[1] == "-m":
        rest = rest[2:]
    return rest


def operands(args: List[str]) -> List[str]:
    return [arg for arg in args if not arg.startswith("-") or arg == "-"]


def git_change(args: List[str]) -> Tuple[Optional[str], Optional[str]]:
    """(subcommand that changes the repository, the -C directory) for a git argv without `git`.

    `git worktree add/remove` is allowed: review and test-auditor create throwaway worktrees.
    """
    directory: Optional[str] = None
    index = 0
    while index < len(args) and args[index].startswith("-"):
        if args[index] == "-C" and index + 1 < len(args):
            directory = args[index + 1]
            index += 2
        elif args[index] in ("-c", "--git-dir", "--work-tree", "--namespace") and index + 1 < len(args):
            index += 2
        else:
            index += 1
    if index >= len(args):
        return None, directory
    sub, rest = args[index], args[index + 1:]
    if sub in GIT_MUTATING:
        return sub, directory
    if sub == "apply":
        return (None if any(flag in rest for flag in GIT_APPLY_READ_ONLY) else sub), directory
    if sub == "stash":
        return (None if rest and rest[0] in ("list", "show") else sub), directory
    if sub in GIT_REF_WRITES and any(arg in GIT_REF_WRITES[sub] for arg in rest):
        return sub, directory
    if sub == "config" and rest and not any(arg in GIT_CONFIG_READS for arg in rest):
        return sub, directory
    return None, directory


def rewrites(words: List[str]) -> Optional[Tuple[str, List[str]]]:
    """(what, paths) for formatters and manifest edits that rewrite files; paths empty means cwd."""
    if not words:
        return None
    program, args = Path(words[0]).name.lower(), words[1:]
    if program.endswith(".exe"):
        program = program[:-4]
    if program == "ruff" and args:
        if args[0] == "format" and not {"--check", "--diff"} & set(args):
            return "ruff format", operands(args[1:])
        if args[0] == "check" and {"--fix", "--unsafe-fixes"} & set(args) and "--no-fix" not in args:
            return "ruff check --fix", operands(args[1:])
    if program == "black" and not {"--check", "--diff"} & set(args):
        return "black", operands(args)
    if program == "isort" and not {"--check-only", "--check", "--diff", "-c"} & set(args):
        return "isort", operands(args)
    if program == "dotnet" and args:
        if args[0] == "format" and "--verify-no-changes" not in args:
            return "dotnet format", []
        if args[0] in ("add", "remove") and ("package" in args or "reference" in args):
            return f"dotnet {args[0]} {'package' if 'package' in args else 'reference'}", []
        if args[0] == "new":
            return "dotnet new", []
    if program in ("uv", "poetry", "pdm") and args and args[0] in ("add", "remove", "lock", "init"):
        if not (args[0] == "lock" and {"--check", "--locked", "--dry-run"} & set(args)):
            return f"{program} {args[0]}", []
    if program == "patch" and "--dry-run" not in args:
        return "patch", []
    return None


class Shell:
    """Walks one command line, following `cd` and plain assignments, and lists the paths it writes.

    A path is None when it cannot be known before the command runs: it starts with a variable set
    from command output (`d=$(mktemp -d)`), or it is relative after a `cd` to such a place.
    """

    def __init__(self, cwd: Optional[Path], powershell: bool, variables: Optional[Dict[str, str]] = None):
        self.cwd = cwd
        self.powershell = powershell
        self.variables: Dict[str, str] = dict(variables or {})
        self.writes: List[Tuple[str, Optional[Path]]] = []

    def substitute(self, text: str) -> str:
        def value(match: "re.Match[str]") -> str:
            name = match.group(1) or match.group(2) or match.group(3)
            if name in self.variables:
                return self.variables[name]
            return os.environ.get(name, UNKNOWN)

        text = re.sub(r"\$\(.*?\)|`.*?`", UNKNOWN, text) if not self.powershell else re.sub(r"\$\(.*?\)", UNKNOWN, text)
        return VARIABLE.sub(value, text)

    def locate(self, raw: str) -> Optional[Path]:
        text = self.substitute(raw.replace("\\", "/") if self.powershell else raw)
        if text == "~" or text.startswith("~/"):
            text = os.path.expanduser(text)
        if not text or text.startswith(UNKNOWN):
            return None
        if os.name != "nt" and re.match(r"^[A-Za-z]:/", text):
            return None  # a Windows drive path cannot be on this machine
        path = Path(text.replace(UNKNOWN, "unresolved"))
        if not path.is_absolute():
            if self.cwd is None:
                return None
            path = self.cwd / path
        return Path(os.path.abspath(str(path)))

    def add(self, what: str, raw: str) -> None:
        self.writes.append((what, self.locate(raw)))

    def change_directory(self, raw: Optional[str]) -> None:
        if raw is None:
            self.cwd = Path(os.path.expanduser("~"))
        elif raw == "-":
            self.cwd = None
        else:
            self.cwd = self.locate(raw)

    def run(self, command: str) -> List[Tuple[str, Optional[Path]]]:
        for tokens in segments(command, self.powershell):
            words, redirected = split_redirects(tokens)
            for target in redirected:
                self.add(">", target)
            if self.powershell:
                self.powershell_segment(words)
            else:
                self.posix_segment(words)
        return self.writes

    def nested(self, command: str, powershell: bool) -> None:
        inner = Shell(self.cwd, powershell, self.variables)
        self.writes += inner.run(command)

    def posix_segment(self, words: List[str]) -> None:
        if words and all(ASSIGNMENT.match(word) for word in words[1 if words[0] in ("export", "local") else 0:]):
            for word in words[1 if words[0] in ("export", "local") else 0:]:
                name, _, raw = word.partition("=")
                self.variables[name] = self.substitute(raw)
            return
        words = command_words(words)
        if not words:
            return
        program, args = Path(words[0]).name, words[1:]
        if program in ("cd", "pushd"):
            self.change_directory(operands(args)[0] if operands(args) else None)
            return
        if program in SHELLS and "-c" in args:
            position = args.index("-c")
            if position + 1 < len(args):
                self.nested(args[position + 1], powershell=False)
            return
        if program in ("pwsh", "powershell", "pwsh.exe", "powershell.exe") and args:
            for position, arg in enumerate(args[:-1]):
                if arg.lower() in ("-command", "-c"):
                    self.nested(" ".join(args[position + 1:]), powershell=True)
                    return
            return
        if program == "git":
            sub, directory = git_change(args)
            if sub:
                self.add(f"git {sub}", directory or ".")
            return
        if program == "tee":
            for arg in operands(args):
                self.add("tee", arg)
        elif program == "sed" and any(re.match(r"^-[a-zA-Z]*i", arg) or arg.startswith("--in-place") for arg in args):
            files = operands(args)
            if not any(arg in ("-e", "--expression", "-f", "--file") or arg.startswith("--expression=") for arg in args):
                files = files[1:]  # the first operand is the script
            for name in files:
                self.add("sed -i", name)
        elif program in PATH_COMMANDS:
            for arg in operands(args):
                self.add(program, arg)
        elif program in MODE_FIRST_COMMANDS:
            for arg in operands(args)[1:]:
                self.add(program, arg)
        elif program in DEST_COMMANDS and operands(args):
            self.add(program, operands(args)[-1])
        elif program == "truncate":
            values = {args[i + 1] for i, arg in enumerate(args[:-1]) if arg in ("-s", "--size", "-r", "--reference")}
            for arg in operands(args):
                if arg not in values:
                    self.add("truncate", arg)
        elif program == "dd":
            for arg in args:
                if arg.startswith("of="):
                    self.add("dd", arg[3:])
        else:
            rewrite = rewrites(words)
            if rewrite:
                what, paths = rewrite
                for path in paths or ["."]:
                    self.add(what, path)

    def powershell_segment(self, words: List[str]) -> None:
        if words and words[0] == "&":
            words = words[1:]
        if not words:
            return
        head = words[0].lower()
        if head in ("cd", "set-location", "sl", "chdir", "pushd", "push-location"):
            rest = [w for w in words[1:] if not w.startswith("-")]
            self.change_directory(rest[0] if rest else None)
            return
        kind = PS_CMDLETS.get(head)
        if kind is None:
            self.posix_segment(words)  # external programs: git, dotnet format, ruff ...
            return
        paths: List[str] = []
        name: Optional[str] = None
        destination: Optional[str] = None
        expect: Optional[str] = None
        position = 0  # positional 0 is the path; 1 is the destination of a move or copy, else a value
        continued = False
        for word in words[1:]:
            if expect is not None:
                if expect == "path":
                    paths += [part for part in word.split(",") if part]
                elif expect == "name":
                    name = word
                elif expect == "destination":
                    destination = word
                expect = None
            elif word.startswith("-") and len(word) > 1:
                lower = word.lower().split(":")[0]
                if lower in PS_PATH_PARAMS:
                    expect = "path"
                elif lower == "-name":
                    expect = "name"
                elif lower == "-destination":
                    expect = "destination"
                elif lower in PS_VALUE_PARAMS:
                    expect = "skip"
            elif position == 0 or continued:
                paths += [part.strip() for part in word.split(",") if part.strip()]
                continued = word.endswith(",")  # `a.cs, b.cs` is one list argument
                position = 1
            else:
                if kind in ("move", "copy") and destination is None:
                    destination = word
                position += 1
        targets: List[str] = []
        if kind == "new" and name is not None:
            targets.append(f"{paths[0].rstrip('/')}/{name}" if paths else name)
        elif kind == "new":
            targets += paths
        elif kind == "copy":
            targets += [destination] if destination else []
        elif kind == "move":
            targets += paths + ([destination] if destination else [])
        else:
            targets += paths
        for target in targets:
            self.add(words[0], target)


def shell_targets(command: str, cwd: Path, powershell: bool) -> List[Tuple[str, Optional[Path]]]:
    return Shell(cwd, powershell).run(command)


# --- Decision ------------------------------------------------------------------------------------


def temp_roots() -> List[str]:
    roots = {tempfile.gettempdir(), os.environ.get("TMPDIR") or "", os.environ.get("TEMP") or "", "/tmp",
             "/var/folders"}
    return sorted({os.path.realpath(root) for root in roots if root})


def is_throwaway_worktree(top: Path) -> bool:
    """A linked worktree (its .git is a file) under the temp directory, as `mktemp -d` makes."""
    if not (top / ".git").is_file():
        return False
    real = os.path.realpath(str(top))
    return any(real.startswith(root.rstrip(os.sep) + os.sep) for root in temp_roots())


def allowed(agent: str, what: str, path: Path, top: Path) -> bool:
    if what.startswith("git ") or not is_test_path(path, top):
        return False
    if agent == TEST_WRITER:
        return True
    return agent == REVERT_CHECKER and is_throwaway_worktree(top)


def violations(agent: str, writes: List[Tuple[str, Optional[Path]]]) -> List[str]:
    problems: List[str] = []
    for what, path in writes:
        if path is None:
            continue
        top = work_tree_top(path)
        if top is None or allowed(agent, what, path, top):
            continue
        problems.append(f"{what} would change {path}")
    return problems


def main(event: Dict[str, Any]) -> int:
    tool = event.get("tool_name")
    agent = own_agent(str(event.get("agent_type") or ""))
    if agent is None or tool not in FILE_TOOLS + SHELL_TOOLS:
        return 0
    cwd = project_root(event)
    mode = hook_mode(load_config(cwd), "guard_agents")
    if mode == "off":
        return 0
    tool_input = event.get("tool_input") or {}
    writes: List[Tuple[str, Optional[Path]]] = []
    if tool in FILE_TOOLS:
        raw = tool_input.get("file_path") or tool_input.get("notebook_path")
        if raw:
            writes.append((str(tool), Path(os.path.abspath(str(cwd / str(raw))))))
    else:
        writes = shell_targets(str(tool_input.get("command") or ""), cwd, powershell=tool == "PowerShell")
    problems = violations(agent, writes)
    if not problems:
        return 0
    if agent == TEST_WRITER:
        limit = ("adversarial-tester writes only test files (under tests/ or test/, test_*.py, *_test.py, "
                 ".NET test projects) and runs no git command that changes the repository")
        advice = "Report the missing seam, dependency or fix as a finding instead of making it."
    elif agent == REVERT_CHECKER:
        limit = ("test-auditor does not modify the review tree; it may only copy test files into its own "
                 "throwaway worktree under the temp directory")
        advice = ("For a revert check, create the worktree with `mktemp -d` and `git worktree add --detach`, and "
                  "copy tests into it by absolute path.")
    else:
        limit = f"{agent} is a read-only reviewer and does not modify the repository it reviews"
        advice = ("Put the fix or the failing test in your report as text, and keep scratch files outside the "
                  "repository (for example under $TMPDIR).")
    reason = f"engineering-standards: {limit}. Blocked: {'; '.join(problems[:3])}. {advice}"
    pre_tool_decision("ask" if mode == "ask" else "deny", reason)
    return 0


if __name__ == "__main__":
    run_hook(main)
