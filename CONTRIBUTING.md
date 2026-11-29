# Contributing

Proposals are welcome. The bar is high on purpose: staff and principal engineers should read every rule
and nod.

## Proposing a rule
Open an issue or PR with:
1. **The failure.** A real example of an agent or engineer getting it wrong: a diff, an incident, a
   review comment. Rules without a real failure are declined.
2. **The source.** A primary source (book chapter, RFC, official docs, a postmortem), linked or named so a
   reader can check it. Quote only what you have checked. A rule with no public source says so:
   `**Source:** House policy — <the reason>`. "Experience" is not a source.
3. **The exception.** When the rule does not apply.
4. **The enforcement**, if any: a lint rule, analyzer, test or hook.
5. **An eval case** under `evals/` that fails without the rule and passes with it.

Use the rule format in `AGENTS.md`. Never reuse a retired rule ID. A rule with nothing to show in code
writes `**Bad / good:** n/a — <why>` rather than leaving the label out.

## Changing a skill
- Keep SKILL.md under 300 lines; put depth in `references/`.
- Descriptions say when to use the skill, never how it works.
- Run `make check` and `make test`. If behaviour changed, run the relevant evals:
  `claude plugin eval . --case '<skill>-*'`.
- Mark a self-contained Python snippet with `<!-- snippet: <rule-id>-<name> -->` on the line before its
  fence, and add a test in `tests/snippets/test_*.py` that loads it and asserts what the prose promises.
  Run `make snippets` (needs uv; `make all` runs it when uv is installed). `make check` fails on a
  malformed or duplicate anchor, or one that no test loads.
- Bump the version in `.claude-plugin/plugin.json` and add a `CHANGELOG.md` entry.

## What does not belong here
- Company- or team-specific conventions. Put those in an overlay (`docs/overlays.md`).
- Frontend guidance.
- Restatements of what a linter already enforces, or of what a capable model does unprompted.
