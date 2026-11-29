---
name: learn
description: Use when the user has corrected the agent and wants the correction to stick, or the same correction has come up twice, or the user says "remember this", "don't do that again" or "make this a rule".
disable-model-invocation: true
argument-hint: "[the correction, or blank to use the latest one]"
---

# Learn

Turn a correction into something that stops the mistake next time, using the strongest mechanism
that fits. Prose in CLAUDE.md works by probability and costs attention on every task; a lint rule,
an analyzer setting, a hook or a test works every time and costs nothing until it fires. So the order
of preference is fixed: **a lint rule or analyzer config, then a hook or a test, then one line in
CLAUDE.md.** Each rule should trace to a real mistake, which is what keeps the file short and obeyed.

Correction: `$ARGUMENTS`

## Process
1. **State the mistake and the rule.** From the arguments or the most recent correction in the
   conversation, write: what the agent did, what the user wanted instead, and why (ask if the why is
   unclear; a rule without its reason gets misapplied). Generalise one step, no further: "used
   `datetime.now()`" becomes "use timezone-aware UTC time", not "be careful with time". Done when you
   have a one-sentence rule with a reason, and an example of the mistake.

2. **Check it is not already covered.** Search CLAUDE.md / AGENTS.md, the lint and analyzer config,
   `.claude/settings.json` hooks and this plugin's standards. If a rule exists and was ignored, the
   fix is a stronger mechanism, not a second copy. Done when you know whether this is new or a
   promotion.

3. **Pick the strongest mechanism that can express it.**
   - **Lint or analyzer rule** when the mistake is visible in syntax. Examples: ruff `DTZ005`
     (`datetime.now()` without tz), ruff `TID251` banned-api for a forbidden import or call with a
     custom message, import-linter contracts for layering, `BannedSymbols.txt` with
     `Microsoft.CodeAnalysis.BannedApiAnalyzers` (RS0030) in .NET, an `.editorconfig` severity raise.
     Check the rule code exists in the installed tool's docs before using it.
   - **Test** when the rule is about structure or behaviour a linter cannot see: an architecture test
     (ArchUnitNET, which the setup template uses, or a pytest that imports modules and checks
     dependencies), a test that every entity has a tenant filter.
   - **Hook** when the rule is about the agent's actions rather than the code: a command it must not
     run, a file it must not edit, a check that must run before finishing.
   - **CLAUDE.md line** only for what none of these can express: a trap in the code, a decision not
     visible in the repo, an exact command. One line, positive, with the reason in a clause:
     "Use `make check`, not `pytest` directly; it also runs the import contracts."

   Done when you have chosen one mechanism and can say why the stronger ones do not fit.

4. **Draft and prove it.** Write the exact change. For a lint rule or test, run it: it must fire on
   the original mistake (write the bad snippet to a scratch file or use the real offending line) and
   report how many existing violations it finds in the repo. If it floods the codebase, propose
   scoping it to new code (per-file ignores with a reason, a baseline) rather than dropping it.
   Done when you have output showing the rule catches the mistake, and the existing-violation count.

5. **Show the diff and ask.** Present the change as a diff with the proof from step 4. Write only
   after the user approves. Done when the change is written, or the user declined.

## Output
```
Mistake: <what happened>   Rule: <one sentence, with reason>
Mechanism: <lint | analyzer | test | hook | CLAUDE.md>, because <why stronger options do not fit>
Change:
    <diff>
Proof: <command> -> <fires on the mistake>; <n> existing violations (<plan for them>)
```

## What not to do
- Do not write to any file before showing the diff and getting approval.
- Do not add a CLAUDE.md line when a lint rule, test or hook can enforce the same thing.
- Do not add emphasis (capitals, "IMPORTANT") to an ignored line; promote it to a mechanism.
- Do not generalise a single correction into a sweeping policy, or record one-off task details.
- Do not invent rule codes; verify each against the tool's documentation.

Sources: Mitchell Hashimoto, "My AI Adoption Journey" (https://mitchellh.com/writing/my-ai-adoption-journey),
on building AGENTS.md from observed bad behaviour plus programmed tools; Every, "Compound
Engineering" (https://every.to/guides/compound-engineering), on making each unit of work make the
next easier; Claude Code best practices on moving rules that must always hold into hooks
(https://code.claude.com/docs/en/best-practices).
