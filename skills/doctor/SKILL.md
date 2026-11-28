---
name: doctor
description: Use when checking that the engineering-standards plugin and a repository's agent setup are healthy, after /standards:setup, when hooks misbehave, or when agent instructions seem to be ignored or contradictory.
disable-model-invocation: true
argument-hint: "[--full]"
---

# Doctor

Check the setup and report; never change anything. The failures this catches are quiet ones:
hooks that point at scripts nobody committed and fail on every edit, a type checker that is not
installed so the post-edit check silently does nothing, a CLAUDE.md that has grown into a changelog,
and three agent instruction files that disagree about the same repo. Each check gives pass, warn or
fail with the evidence and the command that fixes it.

Arguments: `$ARGUMENTS`

## Process
1. **Plugin self-check.** Run `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/doctor.py"` and include
   its output. If the script is missing or `python3` is older than 3.11, that is a fail. Done when the
   output (or the failure) is recorded.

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
   command names an executable or target that exists. With `--full`, run the check command and
   report its result. Done when the config is pass, warn or fail.

5. **Instruction files are lean and consistent.** Find CLAUDE.md, AGENTS.md, `.claude/CLAUDE.md`,
   nested CLAUDE.md files, `.github/copilot-instructions.md`, `.cursorrules`, `.cursor/rules/`.
   - Root CLAUDE.md over 60 lines is a warn; over 100 is a fail.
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
| CLAUDE.md | warn | 142 lines; 80 are release notes | /standards:audit-claude-md |
| Instruction files | fail | AGENTS.md and .github/copilot-instructions.md differ on test command | make one authoritative; others point to it |
Summary: <n> pass, <n> warn, <n> fail
```

## What not to do
- Do not edit, create or delete any file; doctor only reports.
- Do not install tools; give the install command.
- Do not run the full test suite unless `--full` was passed.
- Do not report a pass without having run or read the thing being checked.
