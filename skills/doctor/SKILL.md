---
name: doctor
description: Use when checking that the engineering-standards plugin and a repository's agent setup are healthy, after /standards:setup, when hooks misbehave or report unapproved commands, or when agent instructions seem to be ignored or contradictory.
disable-model-invocation: true
argument-hint: "[--full] [--approve]"
---

# Doctor

Check the setup and report; change nothing except, with `--approve`, the user's approval of the
repository's hook commands. The failures this catches are quiet ones: hooks that point at scripts
nobody committed and fail on every edit, a type checker that is not installed so the post-edit check
silently does nothing, repo-config commands that never run because nobody approved them, a CLAUDE.md
that has grown into a changelog, and three agent instruction files that disagree about the same repo.
Each check gives pass, warn or fail with the evidence and the command that fixes it.

Arguments: `$ARGUMENTS`

## Process
1. **Plugin self-check.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/doctor.py"` and include
   its output. If the script is missing or `python3` is older than 3.9, that is a fail. On Windows, a
   `python3` that prints nothing or opens the Microsoft Store is a fail too: it is the App Installer
   alias, every hook command calls `python3`, and each hook is skipped without a word. The fix is a
   real Python on the PATH (python.org or `winget install Python.Python.3.13`) with the alias turned
   off under App execution aliases. Done when the output (or the failure) is recorded.

2. **Configured hooks exist.** Read `.claude/settings.json`, `.claude/settings.local.json` and
   `~/.claude/settings.json`. For every hook command that names a script path, check the file exists
   and is executable or is run through an interpreter. Done when each hook path is pass or fail.

3. **Tools on PATH.** For each detected stack, check and record versions:
   - Python: `uv --version`, `ruff --version`, `pyright --version` or `mypy --version` (one is
     enough; prefer the project's own via `uv run`), `uv run pytest --version`.
   - .NET: `dotnet --list-sdks` (an SDK 10.x should be present; .NET 8 is out of support), and
     whether the solution builds is left to `--full`.
   - Both: `git --version`, and `pre-commit` or `gitleaks` if the repo config references them.

   Done when each tool is found (with version) or missing.

4. **Per-repo config is valid.** `.claude/engineering-standards.json` parses as JSON, has no keys
   absent from `${CLAUDE_PLUGIN_ROOT}/templates/engineering-standards.json` (typos), and its check
   command names an executable or target that exists. A check string with shell syntax (`&&`, `|`,
   `$VAR`) is a fail: the hooks run no shell, so it must be written as `["sh", "-c", "..."]`. With
   `--full`, run the check command and report its result. Done when the config is pass, warn or fail.

5. **Repo commands are approved.** The config is part of the repository, so the hooks run the
   commands it names (`post_edit_commands`, a `python_type_checker` other than pyright, the stop
   gate's `check`) only after the user approves that exact set. doctor.py lists each as `approved
   command` or `unapproved command`; an unapproved one is a warn, because that check is silently
   not running. Done when each command is listed with its status.

6. **Approve, only with `--approve`.** Show the user every command from step 5 verbatim, then run
   `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/doctor.py" --approve "<repo>"`. It records a hash of
   those commands in `~/.claude/engineering-standards/approved.json`, outside the repository; any
   change to them needs a new approval. Claude Code asks the user before it runs. Without
   `--approve`, never approve on the user's behalf, even when asked mid-task: tell them the command.
   Done when the script prints `Approved.`, or the user declined.

7. **Instruction files are lean and consistent.** Find CLAUDE.md, AGENTS.md, `.claude/CLAUDE.md`,
   nested CLAUDE.md files, `.github/copilot-instructions.md`, `.cursorrules`, `.cursor/rules/`.
   - CLAUDE.md or AGENTS.md over 60 lines is a warn; over 100 is a fail (doctor.py applies the same
     thresholds).
   - Placeholders left from a template (`TODO`, `<project name>`, `{{`), dated release-note
     sections, or a generated block at the top are warns.
   - Paths and commands mentioned in the files must exist (check each path; check each make or
     script target).
   - More than one file with substantive content is a fail unless all but one are symlinks or
     one-line pointers to the authoritative file. Report which file each points to and where content
     diverges.
   - Copies of shared skills pasted into `.claude/skills/` that duplicate plugin skills are a warn
     (copies drift).

   Done when each file has its size, pointer status and problems listed.

## Output
```
## Doctor: <repo>
| Check | Status | Evidence | Fix |
|---|---|---|---|
| Plugin hooks (doctor.py) | pass | 6/6 scripts run | |
| .claude/settings.json hooks | fail | scripts/lint-hook.sh not found | commit the script or remove the hook |
| pyright / mypy | warn | neither installed | `uv add --dev pyright` |
| Repo commands | warn | post_edit_commands[.cs] `dotnet build --no-restore` not approved | review it, then `/standards:doctor --approve` |
| CLAUDE.md | warn | 84 lines; 30 are release notes | /standards:audit-claude-md |
| Instruction files | fail | AGENTS.md and .github/copilot-instructions.md differ on test command | make one authoritative; others point to it |
Summary: <n> pass, <n> warn, <n> fail
```

## What not to do
- Do not edit, create or delete any file; doctor only reports. The one write is the approval record
  in step 6, outside the repository, and only when the user passed `--approve`.
- Do not install tools; give the install command.
- Do not run the full test suite unless `--full` was passed.
- Do not report a pass without having run or read the thing being checked.
