# Verification and delivery rules: full entries

Last verified: 2026-11-28. Assumes git, pytest 9.x, .NET 10 SDK with `dotnet test`.

## Contents
- VER-1 Claims cite a command run in this session
- VER-2 The revert check
- VER-3 Exercise the changed path for real
- VER-4 Verify against the original symptom
- VER-5 Read the result, not the exit code
- VER-6 Run the gate CI runs
- VER-7 Verify delegated work yourself
- VER-8 Fresh-context review before a PR
- VER-9 State what you did not verify
- DEL-1 Small, self-contained PRs
- DEL-2 The PR description carries the evidence
- DEL-3 Every trunk commit builds and passes
- DEL-4 Review to the code-health standard

---

### VER-1 · MUST · Cite a command run in this session, and its output, for every claim of done, fixed or passing
**Why:** An agent's confidence is not correlated with correctness. Anthropic observed Claude marking
features complete without testing them; Böckeler lists "declaring success in spite of red tests" as a
recurring failure. The only claim a reader can trust is one they could reproduce from the text.

**Bad / good:**
```text
Bad:  Fixed the rounding bug in invoice totals. All tests pass.

Good: Fixed the rounding bug in invoice totals (src/billing/totals.py:41, ROUND_HALF_EVEN -> ROUND_HALF_UP
      per the finance spec).
      $ uv run pytest -q
      ........................................................ [100%]
      212 passed in 4.81s
```
**Enforced by:** `stop_gate` hook (opt-in) runs the repo's `"check"` command before the agent may finish;
review.

**Doesn't apply when:** you are reporting progress or a plan and claim nothing about the code's state.
Say "not yet verified" explicitly if the reader might assume otherwise.

**Source:** Simon Willison, "Your job is to deliver code you have proven to work",
https://simonwillison.net/2025/Dec/18/code-proven-to-work/ ; obra/superpowers
`verification-before-completion`, https://github.com/obra/superpowers/tree/main/skills/verification-before-completion ;
Anthropic, "Effective harnesses for long-running agents",
https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents

---

### VER-2 · MUST · Show that every new test fails when the production change is reverted
**Why:** A test written after the code very often passes against the old code too: it asserts something
that was already true, exercises a different branch, or mocks away the line that changed. Running it red
once is the only proof it tests your change. This is the cheapest high-value check in this skill.

**Bad / good:** Bad: a new test that has only ever been seen green. Good: keep the tests, drop the
production change, watch the assertion fail, restore:
```bash
# Keep the tests, drop the production change, run, restore.
git stash push -- src/                      # or: git diff -- src/ > /tmp/fix.patch && git checkout -- src/
uv run pytest tests/billing/test_totals.py -q   # expect: FAILED, with the assertion you wrote
git stash pop
uv run pytest tests/billing/test_totals.py -q   # expect: passed
```
```bash
git stash push -- src/
dotnet test --filter "FullyQualifiedName~InvoiceTotalsTests"   # expect: Failed
git stash pop
```
The failure must be the assertion you wrote, not an import error or a missing symbol. A test that fails
only because a new function does not exist yet proves the test compiles against your code, not that it
checks behaviour; in that case revert the body of the function, not its existence.

**Enforced by:** `test-auditor` agent; `/standards:harden`; review.

**Doesn't apply when:** the change is purely structural (a refactor) and adds no tests; then the proof is
the unchanged suite green before and after. Also not for tests that pin existing behaviour before a
refactor (characterization tests), which are meant to pass on the old code.

**Source:** Willison (an automated test "which should fail if you revert the implementation"),
https://simonwillison.net/2025/Dec/18/code-proven-to-work/ ; superpowers `verification-before-completion`
(write, run, revert, run and see it fail, restore, run).

---

### VER-3 · MUST · Exercise the changed path for real, not only through unit tests
**Why:** Unit tests check the parts. Wiring is where agent-written changes break: the route is not
registered, the DI container cannot build the new service, the setting is read from the wrong env var,
the migration fails on real data, the serializer drops a field. Only running the thing catches these.

**Bad / good:**
```text
Bad:  Added the /refunds endpoint and unit tests for RefundService.

Good: $ uv run uvicorn app.main:app --port 8001 &
      $ curl -s -X POST localhost:8001/refunds -H 'content-type: application/json' \
          -d '{"order_id": "o_123", "amount": "10.00"}' -w '\n%{http_code}\n'
      {"refund_id":"r_9f2","status":"pending"}
      201
      $ curl ... (same body again, same Idempotency-Key)
      {"refund_id":"r_9f2","status":"pending"}
      201          # replay returns the original, no second refund row (checked with psql below)
```
For .NET, `dotnet run` and the same request, or a `WebApplicationFactory` test that goes through the real
pipeline (routing, model binding, filters, DI), not a direct controller call.

**Enforced by:** review; the PR template's "How I verified this" section.

**Doesn't apply when:** the change has no runtime entry point you can reach (a pure library function whose
public API the tests already call), or running it needs production credentials. Then say what you ran
instead and what remains unexercised (VER-9).

**Source:** Willison, "Your job is to deliver code you have proven to work" (manual testing step),
https://simonwillison.net/2025/Dec/18/code-proven-to-work/ ; Anthropic, "Effective harnesses for long-running agents" (end-to-end testing
"as a human user would"), https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents

---

### VER-4 · MUST · Verify against the original symptom or acceptance criterion, not a proxy
**Why:** Agents fix the failing test they wrote, not the bug the user reported, and the two drift apart.
"The new test passes" is a proxy. "The request that returned 500 now returns 200" is the claim.

**Bad / good:**
```text
Bad:  Added a None check in parse_address; test_parse_address_none passes.

Good: The reported failure was `POST /customers` with a UK postcode returning 500.
      Before: 500 {"detail":"Internal Server Error"}   (curl output above)
      After:  201 {"id":"c_77",...}
      Root cause: the regex rejected lowercase postcodes and returned None, which the handler dereferenced.
```
**Enforced by:** review.

**Doesn't apply when:** the original symptom cannot be reproduced in this environment (production-only
data). Say so, show the closest reproduction you have, and flag the gap.

**Source:** superpowers `verification-before-completion` (a fixed bug needs the original symptom re-tested),
https://github.com/obra/superpowers/tree/main/skills/verification-before-completion ; CORE.md invariant 2.

---

### VER-5 · MUST · Read the result: counts, skips, collected items, and masked exit codes
**Why:** Green can be empty. Common false passes: a `-k` or `--filter` expression that matches nothing;
`collected 0 items` because the file name does not match the discovery pattern; a new test silently
skipped by a marker; `cmd | tail -5` reporting the exit status of `tail`; `|| true` in a script; a
parametrized test whose cases all deduplicate to one.

**Bad / good:**
```bash
uv run pytest -k refund | tail -3          # Bad: exit status is tail's; you see three lines
set -o pipefail; uv run pytest -k refund -rs  # Good: real exit status, skip reasons listed
```
Compare the count with the previous full run. A drop you cannot explain is a finding.

**Enforced by:** pytest `strict` mode (pytest 9: `strict_markers`, `strict_xfail`,
`strict_parametrization_ids`, `strict_config`); `xUnit` reports skipped counts; review.

**Doesn't apply when:** n/a.

**Source:** pytest configuration reference, https://docs.pytest.org/en/stable/reference/reference.html ;
GNU Bash manual, "Pipelines" (`pipefail`), https://www.gnu.org/software/bash/manual/html_node/Pipelines.html

---

### VER-6 · MUST · Run the gate CI runs; if you ran less, say exactly what you skipped
**Why:** A local "tests pass" that ran one file, skipped the type checker, or used different flags from CI
is a different claim from "CI will pass". One documented check command, run verbatim locally and in CI,
gives agent and reviewer the same definition of done.

**Bad / good:** Bad: "tests pass" after running one file. Good: the repo's one documented check command, run
verbatim. Where to find it, in order: `.claude/engineering-standards.json` key `"check"`; `make check` / `just
check`; the CI workflow's test job; the repo's CLAUDE.md. Typical shapes:
```bash
uv run ruff format --check . && uv run ruff check . && uv run pyright && uv run pytest
dotnet format --verify-no-changes && dotnet build -warnaserror && dotnet test
```
A green CI run is evidence only if the jobs ran. Workflows that skip on branch-name rules, path filters
or "no changes detected" report success with nothing built or tested; check the run's job list, not the
badge. A branch named outside the pattern a shared workflow expects is the common way this happens.

**Enforced by:** `stop_gate` hook (opt-in); CI.

**Doesn't apply when:** the full suite takes far longer than the task warrants (a 40-minute suite for a
docstring fix). Run the affected subset, name it, and say the full suite was not run.

**Source:** Claude Code best practices ("give Claude something it can run that comes back pass or fail"),
https://code.claude.com/docs/en/best-practices

---

### VER-7 · MUST · Verify delegated work from the diff and your own runs, never from the agent's report
**Why:** A subagent's summary describes what it meant to do. Subagents report success after skipping
steps, editing tests, or solving a different problem. When you relay their report, you make their claim
yours.

**Bad / good:** Bad: "The subagent reports all tests pass." Good: `git diff` (or `git diff <base>...HEAD`) for
what actually changed; re-run the tests it claims pass; spot-check one behaviour it claims to have added.

**Enforced by:** review.

**Doesn't apply when:** the subagent was read-only and returned findings, not changes. Then validate the
findings (VER-8) instead.

**Source:** superpowers `verification-before-completion` (an agent's completion is checked against the
VCS diff, not its report), https://github.com/obra/superpowers/tree/main/skills/verification-before-completion

---

### VER-8 · SHOULD · Get a fresh-context review of non-trivial changes before a PR; validate findings
**Why:** The author's context is full of the reasons the code is right. A reviewer starting from the diff
and the request sees what is actually there. Unvalidated findings are noise that trains people to ignore
review, so each finding is checked before it is reported, and zero findings is a valid result.

**Bad / good:** Bad: the author re-reads their own diff in the context that wrote it. Good: `/standards:review`
runs the standards and spec reviewers plus relevant specialists in fresh
subagents; `finding-validator` tries to prove each finding and drops what it cannot.

**Enforced by:** `/standards:review`.

**Doesn't apply when:** the change is trivial (a typo, a version bump with a green build) or a human
review is already the gate and the change is low risk. Human approvals should scale with risk.

**Source:** Anthropic, "How the Claude Code team does code review" (Oct 2026),
https://claude.dev/blog/solving-code-review-at-anthropic/ ; Google eng-practices, "What to look for in a
code review", https://google.github.io/eng-practices/review/reviewer/looking-for.html

---

### VER-9 · MUST · State what you did not verify, and why
**Why:** Every verification has edges: no access to staging, no Windows machine, a flaky external sandbox.
A hand-off that is silent about its edges reads as complete, and the reviewer skips exactly the part that
needed a human. Naming the gap turns it into a task someone can pick up.

**Bad / good:**
```text
Bad:  Should work on the Azure deployment too.
Good: Not verified: the Blob storage path. No credentials here; the adapter's contract test runs
      against Azurite only. Needs one manual upload on the dev environment after deploy.
```
**Enforced by:** review; the PR template's "Not verified" section.

**Doesn't apply when:** everything in the definition of done was verified. Then say so in one line.

**Source:** Willison, "Your job is to deliver code you have proven to work", https://simonwillison.net/2025/Dec/18/code-proven-to-work/ ;
CORE.md "Before handing off".

---

### DEL-1 · SHOULD · Keep PRs small and self-contained; separate refactors from behaviour changes
**Why:** Review quality falls as size rises, and a mixed refactor-plus-feature diff hides behaviour changes
among moved lines. Google's guide calls about 100 lines usually reasonable and about 1000 usually too large,
and says a 200-line change spread across 50 files is usually too large as well.

**Bad / good:** Bad: a rename, a refactor and a new feature in one 900-line PR. Good: one logical change per
PR; refactor first in its own commit or PR, with tests green before and
after; then the behaviour change. Stack PRs when a feature is large.

**Enforced by:** review; a size warning in CI if the team wants one.

**Doesn't apply when:** a mechanical change (a rename, a generated client, a lockfile) is large but trivially
reviewable; say it is mechanical and how it was generated.

**Source:** Google eng-practices, "Small CLs", https://google.github.io/eng-practices/review/developer/small-cls.html ;
Kent Beck, *Tidy First?* (structural and behavioural changes in separate commits).

---

### DEL-2 · MUST · The PR description says what, why, how it was verified, risk and rollback
**Why:** The description is the reviewer's map and the future reader's only record of intent. "Fix bug"
forces the reviewer to reverse-engineer the problem; missing verification forces them to redo it or, more
often, to approve on trust.

**Bad / good:** Bad: "Fix bug". Good: the template and worked example in [handoff-and-pr.md](handoff-and-pr.md).

**Enforced by:** the PR template installed by `/standards:setup`; review.

**Doesn't apply when:** n/a. A one-line change gets a short description, not no description.

**Source:** Google eng-practices, "Writing good CL descriptions",
https://google.github.io/eng-practices/review/developer/cl-descriptions.html ; Willison (paste commands and
output into the PR).

---

### DEL-3 · MUST · Every commit on trunk builds and passes; keep branches short-lived
**Why:** A broken commit on trunk blocks everyone and breaks `git bisect` for every future regression hunt.
Long-lived branches turn integration into a merge event with its own bugs.

**Bad / good:** Bad: merging WIP commits as they are, or merging on red. Good: squash or curate WIP commits
before merge; never merge on red; branches live hours to a couple of
days, with incomplete work behind a flag.

**Enforced by:** branch protection with required status checks; CI.

**Doesn't apply when:** release branches for software with several supported versions in the field.

**Source:** DORA capability "Trunk-based development", https://dora.dev/capabilities/trunk-based-development/ ;
https://trunkbaseddevelopment.com/

---

### DEL-4 · SHOULD · Review to the code-health standard and label comment severity
**Why:** Reviews stall when reviewers block on preference, and authors waste time when they cannot tell a
blocking defect from a suggestion. Google's standard: approve once the change clearly improves the overall
health of the code, even if it is not perfect.

**Bad / good:** Bad: blocking on preference, or comments that don't say whether they block. Good: prefix
non-blocking comments (`Nit:`, `Optional:`, `FYI:`); explain the reason for blocking ones;
leave style to the formatter and linter.

**Enforced by:** review.

**Doesn't apply when:** security, data-loss or correctness defects: those block regardless of overall health.

**Source:** Google eng-practices, "The Standard of Code Review",
https://google.github.io/eng-practices/review/reviewer/standard.html
