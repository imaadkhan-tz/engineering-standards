---
name: debugging
description: Use when a test fails, code throws or behaves unexpectedly, output is wrong, something works in one environment but not another, a regression appears, performance suddenly degrades, or a previous fix did not work.
---

# Debugging

Debugging is running experiments, not reading code until a story feels right. The agent failure is
a confident narrative: it reads the stack trace, guesses a cause, edits three things, sees green
once, and reports a fix for a bug it never reproduced. The discipline is a loop you can run in
seconds that shows the failure, one written hypothesis at a time, one change per experiment, and a
hard stop when two attempts have failed. A fix you cannot explain is a coincidence.

## When to use
- A test, build, type check or CI job fails and the cause is not obvious from the first error.
- A bug report, wrong output, a 500, a hang, a crash, a leak, or a sudden slowdown.
- "Works locally, fails in CI/staging/prod", or "it worked last week".
- A fix you or someone else applied did not work, or the failure is intermittent.

## When not to use
- The cause is plain from the first error and the fix is one line you can explain (a typo, a missing
  import). Fix it, then still verify (see `verifying-work`).
- Designing tests for new behaviour: use `writing-tests`.
- Steady-state performance work with no regression: use `optimizing-performance`.

## Process
1. **Build a red loop.** Write the smallest command that shows the failure: a failing test, a
   script, a `curl`, a container with the same image. Run it. Done when you can name one command you
   have already run that goes red for the reported reason (DBG-1).
2. **Tighten it.** Make the loop fast and deterministic: cut the input down, run one test not the
   suite, pin the seed, fake the clock, remove the network. A 2-second loop that fails every time
   beats a 30-second loop that fails sometimes. For intermittent failures, loop it
   (`for i in $(seq 50); do ...; done`, or `pytest --count` if pytest-repeat is already installed) until the failure rate is measurable. Done when the loop
   is as fast as you can reasonably make it and fails on every run, or at a rate you have measured (DBG-5).
3. **Read the first failure.** Read the whole error, the full stack trace, and the chained causes
   (`The above exception was the direct cause`, `InnerException`). Find the earliest failure in the
   log or build output; later errors are often fallout. Check what the code actually received: print
   or log the real values at the boundary. Done when you can state where the failure starts and the
   actual values involved (DBG-8).
4. **Check the facts you are assuming.** Installed versions, which config file loaded, which env vars
   are set, which code path ran, what the library actually does. Read the installed source rather than
   recalling the API. Done when every fact your hypothesis depends on has been checked, not assumed (DBG-7).
5. **Narrow mechanically when you can.** If there is a known-good commit, `git bisect run` your red
   loop. If there is a known-good input or config, halve the difference. Done when the search has
   found the commit or the minimal input, or you have a reason it cannot (DBG-6).
6. **One hypothesis, one change.** Write "I think X causes this because Y; if so, changing Z will
   make the loop go green (or change in this specific way)". Make that one change, run the loop,
   record the result in the hypothesis log. Revert experiments that did not confirm. Done when a
   hypothesis is confirmed by the loop and you can explain the mechanism (DBG-2).
7. **Stop after two failed fixes.** If two attempts at the same problem have failed, stop editing.
   Write down what you know, what you ruled out, and what you have not checked. Re-plan from the
   evidence or ask. Done when the next attempt comes from new evidence, not a new guess (DBG-3).
8. **Fix the cause, keep the loop.** Turn the red loop into a regression test that fails before the
   fix and passes after it. Fix at the layer where the defect lives, not where it surfaced. Done when
   the test went red then green, the original symptom is gone, and you can name the root cause (DBG-4).
9. **Look for siblings.** Search for the same defect elsewhere: the same call pattern, the same
   copied block, other callers relying on the same wrong assumption. Fix them or list them. Done when
   the search is done and its result is in the hand-off (DBG-9).

## The hypothesis log
Keep it in the conversation or a scratch file while debugging, and put the summary in the hand-off.

```text
H1: Timeout because the pool is exhausted (pool_size=5, 8 workers).
    Test: log pool.checkedout() at failure.  Result: 2/5 checked out. Ruled out.
H2: Timeout because the query does a seq scan after the 0042 migration dropped the index.
    Test: EXPLAIN ANALYZE on staging copy.  Result: Seq Scan, 4.1s. Confirmed.
Fix: restore index in 0043; regression test asserts the plan uses ix_orders_customer_id.
```

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- DBG-1: Reproduce first; form no hypothesis until a red loop has run.
- DBG-2: Test one written hypothesis at a time, changing one variable per experiment.
- DBG-3: After two failed attempts at the same problem, stop and re-plan from evidence.
- DBG-4: Treat limit bumps, sleeps, retries, widened types and suppressions as non-fixes unless you name the root cause.
- DBG-5: Make the loop fast and deterministic before you make it pass.
- DBG-6: Bisect when a known-good revision or input exists.
- DBG-7: Read the installed library's source and version instead of recalling its API.
- DBG-8: Start from the first failure and the actual values, not the loudest error.
- DBG-9: After the fix, search for the same defect elsewhere and report what you found.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "I can see the bug from the stack trace." | Then the red loop takes a minute to write and proves it. Stack traces show where it crashed, not why. |
| "It's intermittent, so I can't reproduce it." | Intermittent means you have not found the variable yet. Loop it, measure the rate, then vary one thing. |
| "Let me try a couple of things and see." | Two changes at once means you will not know which one mattered, or whether one masked the other. |
| "Bumping the timeout fixed it." | It moved the threshold. Why is it slow? The bug is still there, now with less headroom. |
| "Adding a retry makes it resilient." | A retry around a deterministic bug triples its cost. Retry only failures you have shown are transient. |
| "Third attempt will get it." | Two failures mean your model of the system is wrong. Another guess from the same model fails the same way. |
| "I know how this library works." | You know how some version of it worked. Read the installed one. |
| "Tests pass now, so it's fixed." | Did the original symptom go away, and did the test fail before your change? Otherwise you fixed something else. |
| "It's a flaky test, I'll mark it skip." | A flaky test is a bug in the test or the code, with an owner. Skipping deletes the signal. |

## Red flags
- An edit to production code before any command has shown the failure.
- More than one unrelated change in the diff of a "fix".
- New `time.sleep`, `Task.Delay`, `await asyncio.sleep` in a fix; raised `timeout=`, `max_retries=`, pool
  size, memory limit, or `retry` decorators with no root cause stated.
- New `# type: ignore`, `# noqa`, `cast(Any, ...)`, `!` (null-forgiving), `#pragma warning disable`,
  `[SuppressMessage]`, or a broadened `except` in a fix.
- `@pytest.mark.skip`, `@pytest.mark.flaky`, `[Fact(Skip = ...)]` added to make CI green.
- The phrases "should fix it", "probably caused by", "let me try", "one more thing" on the third attempt.
- Explaining an API from memory ("`client.get` retries by default") without having opened the source or docs for the installed version.
- Fixing the last error in a build log of fifty.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "I reproduced it." | The red loop command and its failing output, matching the reported symptom. | A test that fails for a different reason (import error, wrong fixture). |
| "The root cause is X." | A confirmed hypothesis: the experiment and its result, and the mechanism in one or two sentences. | A plausible story; the fix "working". |
| "It's fixed." | The regression test red before and green after; the original symptom re-run and gone. | Green tests that never failed. |
| "It was flaky, now it's stable." | N runs (state N) of the loop, all green, after a change that removes a named source of nondeterminism. | One green CI run. |
| "The library does X." | The installed version and the source line or official doc for that version. | Memory; a blog post for another major version. |
| "No other instances." | The search you ran (pattern and result). | "I didn't see any." |

## References
- [references/rules.md](references/rules.md): full DBG entries with examples and exceptions. Open when applying or disputing a rule.
- [references/techniques.md](references/techniques.md): building red loops, `git bisect run`, reading installed library source in Python and .NET, intermittent and environment-only failures. Open at steps 1 to 5.
