---
name: audit-claude-md
description: Use when a repository's CLAUDE.md or AGENTS.md has grown long, is ignored by agents, has gone stale, or is duplicated across several agent instruction files that may disagree.
disable-model-invocation: true
argument-hint: "[path to CLAUDE.md or AGENTS.md]"
---

# Audit CLAUDE.md

Cut the repo's agent instruction file down to what the code cannot say for itself, at 60 lines or
fewer at the root. Every line in it is read on every task whether relevant or not, so a line that
restates the linter, lists the tech stack or says "write clean code" costs attention and buys
nothing. What earns a place: exact commands, traps where the code misleads, decisions that are not
visible in the repo, and corrections that have had to be made twice.

Target: `$ARGUMENTS` (default: the root CLAUDE.md, or AGENTS.md if that is the authoritative file)

## Process
1. **Inventory the instruction files.** Find CLAUDE.md, AGENTS.md, `.claude/CLAUDE.md`, nested
   CLAUDE.md files, `.claude/rules/*.md`, `.github/copilot-instructions.md`, `.cursorrules`. Note
   which are symlinks or pointers and which hold content. Done when you know which file is
   authoritative (ask if two hold real content and neither is clearly primary).

2. **Classify every line** of the authoritative file:
   - **Keep:** exact build, test, lint and single-test commands; traps (an old pattern that is
     everywhere but must not be copied, a misleading name, a required ordering); decisions not in
     the repo; corrections made twice; pointers to deeper docs.
   - **Move:** release notes and feature history to `CHANGELOG.md`; long rationale to an ADR or
     `docs/`; instructions that apply to one directory to a nested CLAUDE.md or a path-scoped
     `.claude/rules/` file.
   - **Delete:** technology lists and directory trees the agent can read from the repo; generated
     blocks; restated linter, formatter or type-checker config; generic slogans ("follow best
     practices", "write tests"); placeholders; anything already in this plugin's core rules.
   - **Fix:** commands or paths that no longer exist. Check each path and run each command's
     cheapest form (`make -n <target>`, `--help`) to confirm.

   Done when every line has a class and each Fix has the evidence.

3. **Resolve duplicates.** Choose one authoritative file. Each other entry point becomes a symlink
   or a one-line pointer (`@AGENTS.md` in CLAUDE.md, or "See CLAUDE.md." in
   `copilot-instructions.md`). Where duplicates disagree, show both versions and ask which is right.
   Done when every other file has a proposed pointer.

4. **Draft the new file.** Order: commands, then traps, then decisions, then pointers. One line per
   item where possible, positive phrasing, reason in a clause. Tool-written content goes between
   markers at the bottom or in a separate imported file. Done when the root file is 60 lines or
   fewer, or each line over the budget has a stated reason to stay.

5. **Show the diff and ask.** Show the before and after line counts, the diff, and where each moved
   line went. Write only after approval, including the moved content and the pointers. Done when the
   files are written or the user declined.

## Output
```
## CLAUDE.md audit: <path>   <before> -> <after> lines
Kept <n> | Moved <n> (CHANGELOG.md <n>, docs/adr <n>, services/api/CLAUDE.md <n>) | Deleted <n> | Fixed <n>
Duplicates: .github/copilot-instructions.md -> pointer to AGENTS.md (differed on test command; you chose `make test`)
<diff>
```

## What not to do
- Do not write anything before showing the diff and getting approval.
- Do not delete a trap or decision because it looks odd; ask what it protects against.
- Do not keep content because it is true; keep it because the code cannot say it.
- Do not move content to a file nothing points to.
- Do not add new rules during an audit; that is `/standards:learn`.

Sources: Claude Code best practices on what belongs in CLAUDE.md
(https://code.claude.com/docs/en/best-practices); HumanLayer, "Writing a good CLAUDE.md"
(https://www.humanlayer.dev/blog/writing-a-good-claude-md), root file under sixty lines; getsentry
`agents-md` skill (https://github.com/getsentry/skills): no restated linter config, no slogans, one
file with the others symlinked.
