# Hand-offs and PR descriptions

Last verified: 2026-11-28.

## Contents
- What every hand-off contains
- The PR description template
- A worked example
- Hand-off to another agent or a later session
- Writing rules

A hand-off is the moment work changes owner: to a reviewer, to the person who asked, to another agent,
or to your own next session after `/clear`. Its job is to let the new owner trust the work without
redoing it, and to show exactly where trust is not yet earned.

## What every hand-off contains

| Section | What goes in it | Common failure |
|---|---|---|
| **What and why** | One or two sentences on the change and the problem it solves. Link the issue or spec. | A list of files touched. The diff already says that. |
| **How** | Only what the diff does not make obvious: the approach chosen, the alternative rejected and why, anything surprising. | Narrating the diff line by line. |
| **Verification** | Each command you ran after the final edit, with the relevant output (counts, status codes, rows). The revert check for new tests. The real exercise of the changed path. | "All tests pass." with no output; output from before the last edit. |
| **Not verified** | What you could not check, why, and what would check it. | Silence, or "should work in prod". |
| **Assumptions** | Choices you made where the request was ambiguous, each in one line. | Assumptions buried in code comments or not stated at all. |
| **Risk and rollback** | What could break, who would notice, and how to undo it (revert is safe? migration reversible? flag to turn off?). | "Low risk." with no reason. |
| **Not done / follow-ups** | Anything out of scope you noticed, any stub left, any test you could not write. | Leaving a TODO in the code instead. |

Scale it to the change. A one-line fix needs one line per section, or "n/a". Never drop Verification.

## The PR description template

~~~markdown
## What and why
<One or two sentences. Fixes #123.>

## How
<Only what the diff does not make obvious. Alternatives considered, if any.>

## How I verified this
```text
$ <command>
<relevant output>
```
- New tests fail without the change: <command and the failing assertion, or "n/a: refactor, suite unchanged">
- Changed path exercised: <request/CLI/job and its observed result>

## Not verified
<What, why, and what would verify it. Or "Nothing outstanding.">

## Risk and rollback
<What could break; how to roll back; any migration or flag.>

## Notes for the reviewer
<Where to start reading; anything mechanical that can be skimmed.>
~~~

The title is an imperative summary of the behaviour change ("Reject refunds above the captured amount"),
not of the activity ("Refund fixes").

## A worked example

~~~markdown
## What and why
Refunds above the captured amount were accepted and failed later at the payment provider with a
generic 502, leaving a pending refund row. Reject them at the API with 422. Fixes #481.

## How
Validation lives in `RefundRequest` (the boundary model), not the service, so the service keeps
trusting its input. The provider's own error is still mapped, for captures that change between our
check and the call; that path now returns 409 instead of 502.

## How I verified this
```text
$ uv run ruff check . && uv run pyright && uv run pytest -q
All checks passed!
0 errors, 0 warnings, 0 informations
318 passed in 9.12s
```
- New tests fail without the change: with `src/` stashed,
  `tests/refunds/test_create_refund.py::test_rejects_amount_above_captured` fails with
  `assert 201 == 422`.
- Changed path exercised: `curl -X POST localhost:8001/refunds -d '{"order_id":"o_1","amount":"60.00"}'`
  against a 50.00 capture returns `422 {"type":".../refund-exceeds-capture", ...}`; no row in `refunds`
  (`select count(*) from refunds where order_id='o_1'` → 0).

## Not verified
The 409 path against the real provider sandbox; the provider fake covers it. Worth one manual check
on staging.

## Risk and rollback
Clients that relied on the old 502 will now see 422/409. Our two internal callers treat any 4xx as
final, checked in their code. Plain revert is safe; no migration.
~~~

## Hand-off to another agent or a later session

When the next owner is an agent (a subagent, or you after `/clear` or compaction), also leave:
- **State**: which steps of the plan are done, which is in progress, and the exact command that shows
  the current state (`make check` output, the failing test name).
- **Ruled out**: hypotheses already tested and disproved, with the evidence, so nobody tests them again.
- **Next step**: one concrete action, not "continue".

Write this to a progress file the repo already uses, or to the hand-off message. Do not create a new
documentation file for it unless asked.

## Writing rules
- Lead with the outcome. The first sentence says what is now true that was not before.
- Show output, trimmed to what proves the claim. Keep counts, status codes and the failing assertion;
  drop progress bars.
- Use plain words. "Fixed", "verified" and "done" are claims; each needs its evidence next to it.
- Avoid the hedges that hide gaps: "should", "I believe", "seems to", "probably". If you are unsure, the
  thing goes under Not verified.
- Avoid praise and filler: "comprehensive", "robust", "seamless", "production-ready". Show the evidence
  and let the reader judge.

**Sources:** Google eng-practices, "Writing good CL descriptions",
https://google.github.io/eng-practices/review/developer/cl-descriptions.html ; Simon Willison, "Your job is
to deliver code you have proven to work", https://simonwillison.net/2025/Dec/18/code-proven-to-work/ ;
Anthropic, "Effective harnesses for long-running agents" (progress notes for the next session),
https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
