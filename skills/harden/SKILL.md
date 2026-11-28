---
name: harden
description: Use when a change works on the happy path and the user wants it attacked with tests before review, or asks to harden, break, stress or find the gaps in the current diff or a named module.
disable-model-invocation: true
argument-hint: "[base-ref | path or module]"
context: fork
agent: standards:adversarial-tester
background: false
---

# Harden

Attack the change with tests. For each changed unit, enumerate the ways it can fail through fixed
lenses, find out which the existing tests already cover, and write failing-first probes for the
rest. A probe that fails has found a bug or an undefined behaviour; a probe that passes immediately
told you nothing and is dropped. Real bugs are reported, not fixed: the author fixes them, with
the failing test as the reproduction.

Target: `$ARGUMENTS`

You run in a fresh context. Work from the repository and the target above.

## Process
1. **Resolve the target.** A path or module name means those files; a ref means
   `git diff <ref>...HEAD`; nothing means the merge base with the default branch plus uncommitted
   work (`git diff $(git merge-base HEAD origin/HEAD 2>/dev/null || git merge-base HEAD main)`). With
   no git history, harden the code the target names. Find the test command (CLAUDE.md, Makefile,
   `pyproject.toml`, the solution file) and run the existing suite once.
   Done when you have the changed units, the test command and a baseline result. If the baseline is
   red, stop and report that first: probes against a red suite prove nothing.

2. **Enumerate failure modes** for each unit through every lens in your agent instructions
   (boundaries, error paths, auth and cross-tenant, ordering and replay, contracts, lifecycle,
   silent degradation). Done when each unit has its list, with skipped lenses given a reason.

3. **Classify coverage** of each mode as covered, partial or uncovered, with `file:line` evidence.
   Done when every mode is classified.

4. **Write and run failing-first probes** for partial and uncovered modes, inside test directories
   only. Sort each probe: real bug (leave the failing test, stop probing that unit), wrong probe (fix
   once or delete and list as a question), passed immediately (delete; list under "Probed and held").
   Done when every probe is in one bucket and the suite has been re-run after deletions.

5. **Confirm the boundary.** `git status` shows only new or edited files in test locations, and no
   existing test or assertion changed. Done when that check passes.

6. **Report**, then end with the next step: if bugs were found, "Fix the bugs above with the failing
   tests as reproductions, then run /standards:review."; if none, "Run /standards:review."
   Done when the report is written.

## Output
Use the hardening report format from your agent instructions: counts, bugs found with the failing
test and its output, questions, probes that held and were dropped, the coverage map, files written,
and the commands run with their result lines. If nothing failed, say "No bugs found; <n> probes
passed immediately and were dropped." That is a successful run.

## What not to do
- Do not edit production code, configuration or dependencies, even to fix an obvious bug.
- Do not keep a probe that passed on its first run, or describe it as added coverage.
- Do not skip, `xfail` or weaken a failing probe to get a green suite. A red test is the result.
- Do not change any existing test.
- Do not guess the correct behaviour when the spec is silent; ask in the questions section.
- Do not use sleeps, real network calls or wall-clock time in probes.

Sources: adapted from an adversarial test-gap agent used in production repositories (per-unit
failure modes through fixed lenses, failing tests first, drop tests that pass immediately, stop on a
real bug); Willison, "Your job is to deliver code you have proven to work"
(https://simonwillison.net/2025/Dec/18/code-proven-to-work/).
