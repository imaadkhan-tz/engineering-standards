# Working on this repository

This repo is a Claude Code plugin (`standards`) of backend engineering standards. These rules
are for any agent or person changing it. `CLAUDE.md` is a symlink to this file.

## Commands
- `make check`: validate every skill, agent, hook and manifest (`tools/validate.py`). Must pass before commit.
- `make test`: unit tests for the hook scripts (`tests/hooks`, stdlib `unittest`, no installs).
- `make snippets`: executes every `<!-- snippet: id -->` code block in the references through `tests/snippets` (needs uv). `make check` fails if an anchored snippet has no test.
- `make evals`: run `claude plugin eval` against `evals/` (costs model calls; run before a release).
- `claude plugin validate .`: Claude Code's own manifest and frontmatter check.

## Layout
- `core/CORE.md`: injected into every session by `hooks/scripts/session_start.py`. Hard cap 60 lines.
- `skills/<name>/SKILL.md`: one skill per folder; deep material in `skills/<name>/references/*.md`, one level deep.
- `agents/*.md`: reviewer subagents. They do not modify files unless the file says otherwise.
- `hooks/`: `hooks.json` plus Python stdlib scripts. No third-party imports, ever.
- `templates/`: files `/standards:setup` copies into a project.
- `evals/<case>/`: `prompt.md` + `graders/*.md`, run by `claude plugin eval`.
- `docs/`: for humans. Never referenced from a skill.

## What a rule must have
Every rule in a skill's references uses this shape:

```markdown
### ERR-2 · MUST · Never turn a failure into a plausible value
**Why:** one or two sentences on the failure it prevents.
**Bad / good:** a short snippet pair, Python first; .NET when the idiom differs.
**Enforced by:** tool and rule code (ruff BLE001, CA1031, a hook), or "review".
**Doesn't apply when:** the honest exception.
**Source:** the primary source, linked.
```

- IDs are stable and never reused. Keywords follow RFC 2119 (MUST, SHOULD, MAY).
- A rule earns its place by naming a real failure that agents or engineers actually produce.
  If a capable model already does it unprompted, delete the rule.
- Quote sources only after checking the primary text. Paraphrase CC BY-SA material
  (Trail of Bits); never copy it.
- Record "Last verified: YYYY-MM-DD" and assumed versions at the top of every language reference.
- A rule with no public source says `**Source:** House policy — <reason>`; a rule with no meaningful code
  pair says `**Bad / good:** n/a — <reason>`. `make check` rejects empty or unlinked sources otherwise.
- A runnable Python example gets a `<!-- snippet: <id> -->` line before its fence and a test in
  `tests/snippets/` that asserts what the prose promises.

## What a SKILL.md must have
Frontmatter:
- `name`: lowercase-hyphenated and equal to the folder name. Gerund for discipline skills (`writing-tests`), a verb for commands (`review`).
- `description`: starts with "Use when", says only when to use the skill, never how it works
  (an agent that reads a workflow summary follows the summary instead of the skill). Third
  person, under 500 characters. Quote the value if it contains `: `.
- `paths`: for language packs only.
- `disable-model-invocation: true`: for user-invoked commands. Commands that should also start when the user asks in plain words (`review`, `harden`) omit it and keep `argument-hint`.

Body, in this order, under 300 lines:
1. One-paragraph core principle.
2. `## When to use` / `## When not to use`.
3. `## Process`: numbered steps, each ending in a completion criterion ("Done when ...").
4. `## Rules`: one line per rule, `ID: imperative`, ordered by impact. Full entries live in references.
5. `## Rationalizations to reject`: a table of the excuse and the reality.
6. `## Red flags`: phrases or diff patterns that mean stop and re-check.
7. `## Evidence required`: a table of the claim, the proof, and what is not sufficient.
8. `## References`: links to `references/*.md` with one line on when to open each.

## Writing style
- Write for a capable senior engineer. No tutorials, no restating what the model already knows,
  no restating linter configuration, no generic slogans ("write clean code").
- State the positive target. Use capitals only for the four invariants in `core/CORE.md`.
- One default plus an escape hatch, never a menu of equal options.
- Every rule says when it does not apply. Staff engineers distrust absolutes.
- Python examples first. .NET gets its own idiomatic examples, never a translation.
- No company-specific conventions in this repo. Those go in an overlay (`docs/overlays.md`).

## Before committing
- `make check`, `make test` and `make snippets` pass.
- If you changed a skill's behaviour, add or update its eval case. Graders judge files (`{ source: file, path }`) or the final message; `target: files` is only the list of created paths, and llm judges on `trace` see a window that hook events fill.
- Bump `version` in `.claude-plugin/plugin.json` (semver) and add a `CHANGELOG.md` line.
