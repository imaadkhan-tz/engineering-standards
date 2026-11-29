# Debugging rules: full entries

Last verified: 2026-11-28. Assumes git 2.x, Python 3.12+ with uv, .NET 10 SDK.

## Contents
- DBG-1 Reproduce first
- DBG-2 One hypothesis, one variable
- DBG-3 Stop after two failed attempts
- DBG-4 Brute-force changes are not fixes
- DBG-5 Fast, deterministic loop
- DBG-6 Bisect
- DBG-7 Read the installed source
- DBG-8 First failure, actual values
- DBG-9 Search for siblings

---

### DBG-1 · MUST · Reproduce first; form no hypothesis until a red loop has run
**Why:** Without a reproduction you cannot tell a fix from a coincidence, and you will "fix" a cause
that was never the problem. Böckeler records an agent changing Docker architecture settings when the
real cause was copied `node_modules`: a confident diagnosis with no experiment behind it.

**Bad / good:**
```text
Bad:  The KeyError is because the cache returns stale entries. Adding invalidation in save().

Good: $ uv run pytest tests/test_orders.py::test_reorder_after_cancel -x
      E   KeyError: 'sku_123'
      Red loop established (1.4s, fails 10/10). Now forming a hypothesis.
```
**Enforced by:** CORE.md invariant 2; the `debugging-repro-before-fix` eval; review.

**Doesn't apply when:** the reproduction needs something you cannot have (production-only data, a
customer's device). Then build the closest reproduction you can, state the gap, and treat any fix as a
hypothesis that production must confirm, with the metric or log line that will confirm it.

**Source:** Matt Pocock, `diagnosing-bugs` (phase 1 ends when you can name a command you have already run
that goes red), https://github.com/mattpocock/skills/blob/main/skills/engineering/diagnosing-bugs/SKILL.md ;
obra/superpowers `systematic-debugging`, https://github.com/obra/superpowers/tree/main/skills/systematic-debugging ;
David Agans, *Debugging* (2002), rule "Make it fail"; Birgitta Böckeler, "The role of developer skills in
agentic coding", https://martinfowler.com/articles/exploring-gen-ai/13-role-of-developer-skills.html

---

### DBG-2 · MUST · Test one written hypothesis at a time, changing one variable per experiment
**Why:** Change two things and a green result cannot say which mattered; one change may fix the bug
while the other adds a new one, or masks it. Writing the hypothesis down, with the prediction it makes,
forces you to notice when the result contradicts it rather than rationalising it.

**Bad / good:**
```text
Bad:  Updated the driver, increased pool_size, and added a retry. Works now.

Good: H3: the deadlock is lock-order inversion between transfer() and settle().
      Prediction: forcing both to lock accounts in id order removes it.
      Change: sort account ids before SELECT ... FOR UPDATE in transfer() only.
      Result: 0 deadlocks in 200 concurrent runs (was 14/200). Confirmed.
```
Revert each experiment that does not confirm its hypothesis before starting the next, so the working tree
holds only confirmed changes.

**Enforced by:** review (the hypothesis log in the hand-off).

**Doesn't apply when:** you are deliberately searching (bisecting commits, halving an input), where each step
is mechanical and the "hypothesis" is the half you are testing.

**Source:** superpowers `systematic-debugging` (single hypothesis, one variable at a time, no fixes stacked on
fixes); Agans, *Debugging*, rules "Change one thing at a time" and "Keep an audit trail".

---

### DBG-3 · MUST · After two failed attempts at the same problem, stop and re-plan from evidence
**Why:** A second failure means your model of the system is wrong. A third attempt from the same model
fails the same way, and each one leaves residue in the code and the context window. Beck names loops as the
first warning sign that an agent has gone off track.

**Bad / good:** Bad: a third fix from the same theory. Good: stop and write down what you know:
```text
Two fixes failed. What I know: fails only with >1 worker; passes with -p no:xdist.
Ruled out: fixture order (H1), stale .pyc (H2).
Not checked: whether both workers share the same temp DB name.
Next: print the DB URL per worker. If shared, the fix is a per-worker database.
```
Then revert the failed attempts, or ask, or re-plan. For an agent session that has drifted, a fresh context
with this summary often works better than continuing.

**Enforced by:** CORE.md "When stuck"; review.

**Doesn't apply when:** the attempts were different, planned experiments in a search (bisect steps), not fixes.

**Source:** Claude Code best practices (after two failed corrections, clear and re-prompt),
https://code.claude.com/docs/en/best-practices ; Kent Beck, "Augmented coding" warning signs (loops),
https://tidyfirst.substack.com/p/augmented-coding-beyond-the-vibes

---

### DBG-4 · MUST · Treat limit bumps, sleeps, retries, widened types and suppressions as non-fixes unless you name the root cause
**Why:** These make the symptom go away while leaving the defect: a raised timeout hides a missing index
until traffic doubles; a sleep hides a race until the machine is slower; `Any` hides a contract mismatch
until it corrupts data; a retry turns a deterministic bug into triple load. Böckeler lists "brute-force fixes
instead of root cause analysis" (raising a memory limit instead of asking why memory use was high) as a
recurring agent failure.

**Bad / good:**
```python
# Bad: the test was flaky, so wait longer.
await asyncio.sleep(2)
assert job.status == "done"

# Good: the root cause was asserting before the worker finished; await the real signal.
await asyncio.wait_for(job.completed.wait(), timeout=5)
assert job.status == "done"
```
```csharp
// Bad: HttpClient.Timeout = TimeSpan.FromMinutes(5);  // "fixes" a slow endpoint
// Good: the endpoint was N+1 over order lines; one projected query; the timeout stays at 10s.
```
A limit change is a legitimate fix when it is the root cause: state the measurement ("p99 payload is 12 MB,
the 10 MB limit was set before attachments existed").

**Enforced by:** `scan_diff` hook flags new suppressions without a reason; review.

**Doesn't apply when:** you are mitigating a live incident. Then the bump is a stated, temporary mitigation
with a follow-up to find the cause, not a fix.

**Source:** Böckeler, "The role of developer skills in agentic coding"; Böckeler, "How far can we push AI
autonomy in code generation?" (brute-force fixes), https://martinfowler.com/articles/pushing-ai-autonomy.html

---

### DBG-5 · SHOULD · Make the loop fast and deterministic before you make it pass
**Why:** Loop speed sets how many experiments you can afford. A slow or flaky loop pushes you towards
guessing because each experiment is expensive and each result is ambiguous. Pocock: a 30-second flaky loop
is barely better than none; a 2-second deterministic one is tight.

**Bad / good:** Bad: re-running the full, flaky suite after every edit. Good: run one test, not the suite;
shrink the input to the smallest that still fails; replace the network with a recorded response; pin seeds
(`pytest --randomly-seed=1234` with pytest-randomly, or `-p no:randomly` to rule ordering out); fake the
clock; start only the container you need. See [techniques.md](techniques.md).

**Enforced by:** review.

**Doesn't apply when:** the bug only appears under load or over time (a leak, a race at scale). Then the loop
is a load script with a measured failure rate, and you accept it is slower.

**Source:** Pocock, `diagnosing-bugs`; Andreas Zeller, *Why Programs Fail* (2nd ed., 2009), on simplifying
failure-inducing input (delta debugging).

---

### DBG-6 · SHOULD · Bisect when a known-good revision or input exists
**Why:** "It worked last week" is a search problem with a guaranteed answer in log2(n) steps. Reading a
week of diffs looking for the cause is slower and often wrong.

**Bad / good:**
```bash
# Good: automate the search with the red loop.
git bisect start HEAD v2.14.0
git bisect run uv run pytest tests/test_export.py::test_csv_header -x -q
git bisect reset
```
`git bisect run` treats exit 0 as good, 125 as "cannot test, skip this commit", other codes from 1 to 127 as
bad, and anything above 127 as abort. Wrap setup failures (a commit that does not build) in a script that
exits 125 so they are skipped instead of counted as bad.

**Enforced by:** review. DEL-3 (every trunk commit builds and passes) is what keeps bisect usable.

**Doesn't apply when:** there is no known-good point, or the failure depends on data or environment rather than
code. Bisect the data or config instead: halve the input, or diff the environments.

**Source:** git-bisect documentation, https://git-scm.com/docs/git-bisect

---

### DBG-7 · MUST · Read the installed library's source and version instead of recalling its API
**Why:** Your memory of a library is a blend of versions. Agents confidently call parameters that were
renamed, rely on defaults that changed between majors, or "fix" a bug by working around behaviour the
library does not have. The installed source is the ground truth, and it is on disk.

**Bad / good:**
```text
Bad:  httpx retries on connect errors by default, so this must be a server issue.

Good: $ uv pip show httpx | head -2      → Version: 0.28.1
      $ uv run python -c "import httpx, inspect; print(inspect.getsourcefile(httpx.HTTPTransport))"
      → .venv/lib/python3.13/site-packages/httpx/_transports/default.py
      Read HTTPTransport.__init__: retries defaults to 0 and applies to connect errors only.
```
For .NET, the resolved version is in `obj/project.assets.json` or `dotnet list package --include-transitive`;
read source through Source Link in the debugger, the package's repository at the matching tag, or a
decompiler (ILSpy) on the DLL in `~/.nuget/packages/<id>/<version>/`.

**Enforced by:** review.

**Doesn't apply when:** the API is a stable part of the language's standard library and the behaviour is not in
question.

**Source:** Simon Willison, "Hallucinations in code are the least dangerous form of LLM mistakes",
https://simonwillison.net/2025/Mar/2/hallucinations-in-code/ ; Python `importlib.metadata`,
https://docs.python.org/3/library/importlib.metadata.html ; Microsoft, "Source Link",
https://learn.microsoft.com/dotnet/standard/library-guidance/sourcelink

---

### DBG-8 · MUST · Start from the first failure and the actual values, not the loudest error
**Why:** One root failure produces a cascade: a failed migration causes forty test errors; a missing env var
causes a `None` that crashes three layers away. Agents tend to fix the last or most visible error. The
earliest failure, and the real values at the point it starts, point at the cause.

**Bad / good:** Bad: fixing the last or loudest error in the log. Good: scroll to the first error in build or
CI output; read chained causes to the bottom (Python's "The above exception was the direct cause of", .NET
`InnerException`); log the real inputs at the boundary rather than inferring them from code.

**Enforced by:** review.

**Doesn't apply when:** the failures are independent (several distinct test failures with different causes).
Then triage them separately, each with its own loop.

**Source:** Agans, *Debugging*, rule "Quit thinking and look"; PEP 3134 (exception chaining),
https://peps.python.org/pep-3134/

---

### DBG-9 · SHOULD · After the fix, search for the same defect elsewhere and report what you found
**Why:** Bugs come in families: the same copied block, the same misuse of an API, the same wrong assumption
in every caller. Fixing one instance and leaving its siblings means the same incident again next month.

**Bad / good:** Bad: fixing the one instance that was reported. Good: grep for the pattern you fixed (the
call, the idiom, the missing filter); check other callers of the function whose contract was misunderstood.
Fix siblings in scope, or list them in the hand-off if fixing them widens the change.

**Enforced by:** review.

**Doesn't apply when:** the defect is genuinely unique (a typo in one literal).

**Source:** Google SRE book, "Postmortem Culture: Learning from Failure" (postmortems exist to prevent
recurrence, not to patch one instance), https://sre.google/sre-book/postmortem-culture/
