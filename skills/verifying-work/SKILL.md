---
name: verifying-work
description: Use when about to say work is done, fixed, passing, working or ready; before committing, opening a PR, or handing off to a person or another agent; and when accepting a subagent's report that its task is complete.
---

# Verifying work

A claim about code is a prediction until a command in this session has tested it. The common
failure: write the change, read it once, feel confident, and report "done". The reader of a hand-off cannot tell confidence from evidence, so the hand-off must carry
the evidence itself: the command, its output, and what it proves. Verification costs minutes; a
false "done" costs a reviewer's trust in every later claim.

## When to use
- About to write "done", "fixed", "works", "passing", "ready for review" or anything that implies them.
- Before a commit, a PR, a hand-off message, or marking a task or checklist item complete.
- When a subagent or tool reports success and you are about to pass that on.

## When not to use
- Mid-task exploration where you claim nothing. Verify when you are about to claim.
- Planning or design discussion with no code change. There is nothing to run yet.

## Process
1. **Name the claims.** Write down each claim the hand-off will make: "the bug is fixed", "the
   endpoint returns 409 on duplicate", "lint and types are clean", "no behaviour changed". Done when
   every sentence of the intended hand-off maps to a row in the evidence table below.
2. **Run the gate.** Run the repository's own check command, the one CI runs. Look for it in
   `.claude/engineering-standards.json` (key `"check"`), then the Makefile, `justfile`, CI workflow,
   or CLAUDE.md. If none exists, run format, lint, type-check and the test suite separately. Done when
   each command has finished in this session and you have read its full result (VER-1, VER-6).
3. **Read the result, not the exit code.** Check the test count against the previous run, look for
   skips, xfails, "collected 0 items", "no tests ran", warnings promoted to errors, and output cut off
   by `| tail` or `| head`. Done when the numbers say what you are about to claim (VER-5).
4. **Prove each new test can fail.** Revert or stash the production change, run the new tests, see
   them fail for the expected reason, restore, and see them pass. Done when you have the red output
   and the green output for each new test (VER-2).
5. **Exercise the changed path for real.** Start the service and send the request, run the CLI, run
   the job or migration against a real database, and try one edge case. For a bug, re-run the original
   reproduction. Done when you have the command and its observed output (VER-3, VER-4).
6. **Check delegated work yourself.** For anything a subagent did, read the diff and re-run its tests.
   Done when your own commands, not its report, back the claim (VER-7).
7. **Review the diff.** Read `git diff` end to end for scope creep, leftovers (debug prints, commented
   code, TODOs), and changes you did not intend. For non-trivial work, run `/standards:review`. Done
   when every changed line traces to the request (VER-8).
8. **Write the hand-off.** What changed and why, commands with output, what you did not verify and
   why, assumptions, risks and rollback. Use [references/handoff-and-pr.md](references/handoff-and-pr.md).
   Done when a reviewer could reproduce your verification from the text alone (VER-9, DEL-2).

## Definition of done
All of these are true, or the hand-off says which one is not and why:
- The repo's check command (format, lint, types, tests) passed in this session; output shown.
- Every new or changed test failed without the production change, and the hand-off shows it.
- The changed path ran for real once, with its output shown; for a bug, the original reproduction now passes.
- The diff contains only what the task needs; structural and behavioural changes are separate commits.
- No test was deleted, skipped or loosened without a stated requirement change.
- Not-done items, assumptions and risks are listed. Nothing says "should".

## Stop gate
A repository may opt in to the plugin's `stop_gate` hook, which runs the `"check"` command from
`.claude/engineering-standards.json` when you try to finish if anything changed this session. It
blocks once on a failure and re-runs on your next attempt; if it still fails, you may stop but the user
is told the work is not verified. Treat it as a
backstop, not your verification. Run the same command yourself before you finish, so the gate
confirms what you already know. If the gate blocks, read its output and fix the cause. Never edit the
config, the command, or the tests to get past it; if the gate itself is wrong, say so and stop.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- VER-1: Cite a command run in this session, and its output, for every claim of done, fixed or passing.
- VER-2: Show that every new test fails when the production change is reverted.
- VER-3: Exercise the changed path for real (request, CLI, job, migration), not only through unit tests.
- VER-4: Verify against the original symptom or acceptance criterion, not a proxy for it.
- VER-5: Read the result: test counts, skips, collected items, and exit codes that a pipe may hide.
- VER-6: Run the gate CI runs; if you ran less, say exactly what you skipped.
- VER-7: Verify delegated work from the diff and your own runs, never from the agent's report.
- VER-8: Get a fresh-context review of non-trivial changes before a PR; validate findings before reporting them.
- VER-9: State what you did not verify, and why, in the hand-off.
- DEL-1: Keep PRs small and self-contained; separate refactors from behaviour changes.
- DEL-2: The PR description says what, why, how it was verified (commands and output), risk and rollback.
- DEL-3: Every commit on trunk builds and passes; keep branches short-lived.
- DEL-4: Review to the code-health standard and label comment severity.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "The change is trivial, it obviously works." | Trivial changes break builds through typos, imports and wrong names all the time. If it is trivial, so is running the check. |
| "I ran the tests earlier." | Earlier is before your last edit. Evidence is from after the final change, in this session. |
| "The tests pass, so it works." | Tests prove what they assert. If nothing asserts the new behaviour, a green suite proves nothing about it. Run the path. |
| "CI will catch it." | CI catches it after a reviewer has spent time on broken code, and CI often runs less than you think. |
| "The subagent said all tests pass." | Reports summarise intent. Read the diff and run the tests yourself. |
| "I can't run it locally, so I'll note it should work." | Then say "not verified: needs X", and say what you did verify. "Should work" hides the gap. |
| "Reverting to check the test fails is overkill." | It is the only proof the test tests your change. Tests written after code often pass against the old code too. |
| "Lint warnings are unrelated to my change." | Show it: run lint on the base commit and compare. Otherwise they are yours. |

## Red flags
- The words "should work", "should be fixed", "looks correct", "I believe this works", "this will", or "Done!" with no command above them.
- A hand-off that lists files changed but no command output.
- `pytest -k <name>` or `dotnet test --filter` as the only test run for a change that touches shared code.
- `| tail -n 20`, `| head`, `|| true`, or `2>/dev/null` on a verification command.
- Test count lower than before; new `skip`, `xfail`, `[Fact(Skip = ...)]`, or `[Ignore]`.
- A test added in the same edit as the fix, with no run showing it failing first.
- "Verified" next to a claim about behaviour that only a running system could show (HTTP status, migration result, log output).
- Editing `.claude/engineering-standards.json`, CI config, or a test right after the stop gate blocked.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "Tests pass." | Full output of the suite run after the last edit: count, 0 failures, skips explained. | A run before the last edit; a filtered run; "tests pass" in prose. |
| "Bug fixed." | The original reproduction, red before and green after, both shown. | New tests passing; the code "now handles" the case. |
| "The new test covers the change." | The test failing with the production change reverted, then passing. | The test passing. |
| "Endpoint / CLI / job works." | The real request or command and its output (status, body, rows, logs). | Unit tests of the handler. |
| "Lint and types are clean." | The repo's lint and type-check output for the whole project or the CI scope. | The editor showing no squiggles; a single-file run. |
| "No behaviour change" (refactor). | The same test suite green before and after, with no test edits in the diff. | "Only moved code." |
| "Subagent finished X." | The diff plus your own run of its tests. | The subagent's summary. |
| "Ready to merge." | Every row above that applies, plus the definition of done. | Confidence. |

## References
- [references/rules.md](references/rules.md): full VER and DEL entries with examples and exceptions. Open when applying or disputing a specific rule.
- [references/handoff-and-pr.md](references/handoff-and-pr.md): what a hand-off and a PR description contain, with a template and a worked example. Open when writing either.
