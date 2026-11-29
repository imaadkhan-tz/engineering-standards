---
name: harden
description: Use when a change works on the happy path and the user wants it attacked with tests before review, or asks to harden, break or stress-test the current diff or a named module.
argument-hint: "[base-ref | path or module]"
context: fork
agent: standards:adversarial-tester
background: false
---

# Harden

Attack the change with tests. For each changed unit, enumerate the ways it can fail through fixed
lenses, find out which the existing tests already cover, and write failing-first probes for the
rest. A probe that fails has found a bug or an undefined behaviour. A probe that passes immediately
found no bug, but it now pins behaviour no test covered before, so it is offered as a regression
test rather than deleted. Real bugs are reported, not fixed: the author fixes them, with the
failing test as the reproduction.

Target: `$ARGUMENTS`

You run in a fresh context. Work from the repository and the target above.

## Process
1. **Resolve the target.** A path or module name means those files. Otherwise find the base: a
   ref means `base=$(git merge-base <ref> HEAD)`; nothing means the merge base with the default
   branch, `base=$(git merge-base HEAD origin/HEAD 2>/dev/null || git merge-base HEAD main 2>/dev/null || git merge-base HEAD master)`.
   The change is `git diff "$base"` (committed and uncommitted work) plus the untracked files from
   `git ls-files --others --exclude-standard`, which `git diff` omits: read each in full as new
   code. A PR number is not a target here: probes belong in the tree the author fixes in, so ask
   for the PR to be checked out first. With no git history, harden the code the target names.
   Record `git status --short`, find the test command (CLAUDE.md, Makefile, `pyproject.toml`, the
   solution file) and run the existing suite once.
   Done when you have the changed units, the starting `git status`, the test command and a baseline
   result. If the baseline is red, stop and report that first: probes against a red suite prove
   nothing.

2. **Enumerate failure modes** for each unit through every lens in your agent instructions
   (boundaries, error paths, auth and cross-tenant, ordering and replay, contracts, lifecycle,
   silent degradation). Done when each unit has its list, with skipped lenses given a reason.

3. **Classify coverage** of each mode as covered, partial or uncovered, with `file:line` evidence.
   Done when every mode is classified.

4. **Write and run failing-first probes** for partial and uncovered modes, in new test files only;
   never add a probe to an existing test file. Sort each probe:
   - **real bug:** keep the failing test and stop probing that unit;
   - **wrong probe:** fix it once, or drop it and list it as a question;
   - **passed immediately:** keep it as a regression test, since no test pinned that behaviour
     before, unless it duplicates an existing test or asserts nothing that could fail (drop those).
     Kept passing probes go in their own new file, apart from the failing ones, so the author can
     drop them all with one delete.

   To drop probes, write the keepers to a fresh file and delete the probe file whole; editing tests
   out one by one looks like test weakening to the `guard_tests` hook. Done when every probe is in
   one bucket and the suite has been re-run.

5. **Confirm the boundary.** Compared with the starting `git status`, the only paths you added are
   new test files, and no file that existed before has changed. Done when that check passes.

6. **Report**, then end with the next step: if bugs were found, "Fix the bugs above with the failing
   tests as reproductions, then run /standards:review."; if none, "Run /standards:review." When
   passing probes were kept, add: "Keep or delete the regression tests in <file>."
   Done when the report is written.

## Output
Use the hardening report format from your agent instructions: counts, bugs found with the failing
test and its output, questions, probes that passed (kept as regression tests or dropped, and why),
the coverage map, files written, and the commands run with their result lines. If nothing failed,
say "No bugs found. <n> probes passed: <k> kept as regression tests in <file>, <d> dropped as
duplicates." That is a successful run.

## What not to do
- Do not edit production code, configuration or dependencies, even to fix an obvious bug.
- Do not present a probe that passed on its first run as a bug found, or mix it in with the failing
  probes.
- Do not skip, `xfail` or weaken a failing probe to get a green suite. A red test is the result.
- Do not change any existing test, or add probes to an existing test file.
- Do not guess the correct behaviour when the spec is silent; ask in the questions section.
- Do not use sleeps, real network calls or wall-clock time in probes.

Sources: this plugin's own method (per-unit failure modes through fixed lenses, failing tests
first, stop on a real bug); Willison, "Your job is to deliver code you have proven to work"
(https://simonwillison.net/2025/Dec/18/code-proven-to-work/).
