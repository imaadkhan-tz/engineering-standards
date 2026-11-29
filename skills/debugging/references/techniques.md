# Debugging techniques

Last verified: 2026-11-28. Assumes Python 3.12+ with uv and pytest 9.x; .NET 10 SDK with xUnit v3.

## Contents
- Building a red loop
- Tightening the loop
- Intermittent failures
- "Works here, fails there"
- Bisecting
- Reading the installed source
- Brute-force fix catalogue

## Building a red loop

Pick the cheapest loop that shows the real symptom, in this order:

| Loop | Use when | Example |
|---|---|---|
| One failing unit or integration test | The bug is reachable through code you can call | `uv run pytest tests/test_x.py::test_case -x -q` |
| A script against the real entry point | Wiring, config or serialization is involved | `uv run python scripts/repro_481.py` |
| A request to the running service | HTTP behaviour, middleware, auth | `curl -s -X POST localhost:8001/... -w '%{http_code}'` |
| The CI job, locally | Only CI fails | the exact CI command in the CI image: `docker run --rm -v "$PWD":/w -w /w <ci-image> <cmd>` |
| A load script | Races, leaks, pool exhaustion | `hey`, `k6`, or an `asyncio.gather` of 200 calls, with the failure rate recorded |

A loop is valid only if it fails for the reported reason. A test that fails on an import error or a missing
fixture is not a reproduction. Once the cause is known, convert the loop into a regression test in the
repo's test suite (see `writing-tests`).

For .NET the shapes are the same: `dotnet test --filter "FullyQualifiedName~OrderTests.Reorder_after_cancel"`,
a `WebApplicationFactory` test for pipeline behaviour, or `dotnet run` plus a request.

## Tightening the loop

- **Shrink the input.** Halve the payload, the dataset, the list of steps, until removing anything more makes
  it pass. Hypothesis does this automatically for property tests; for a failing fixture file, do it by hand
  or with a small script.
- **Cut the scope.** Run the single test with `-x` (stop at first failure) and `-p no:cacheprovider` if stale
  cache is a suspect. In .NET, `--filter` to one test.
- **Remove nondeterminism.** Fix the seed (`--randomly-seed=<n>` with pytest-randomly; `random.seed`,
  `np.random.default_rng(n)`); freeze time (inject a clock, or `time-machine` in Python, `FakeTimeProvider`
  in .NET); replace network calls with a fake at your adapter.
- **Make the failure loud.** Turn warnings into errors for the run (`-W error`), enable asyncio debug mode
  (`PYTHONASYNCIODEBUG=1`), add `faulthandler` (`-X faulthandler`) for hangs and crashes.

## Intermittent failures

1. **Measure the rate.** Run the loop N times and count. `for i in $(seq 100); do uv run pytest tests/t.py -q
   -p no:randomly >/dev/null 2>&1 || echo fail; done | wc -l`. Without a rate you cannot tell whether a change
   helped.
2. **Name the sources of nondeterminism** and toggle them one at a time:
   - test order (`-p no:randomly` vs a fixed seed; pytest-xdist `-n 0` vs `-n 4`)
   - shared state (module globals, class-level caches, a shared database or temp dir between workers)
   - time (midnight, DST, month end, timezone of the CI runner vs your laptop)
   - concurrency (thread or task scheduling; await points; `ConfigureAwait`; connection pools)
   - external services (rate limits, eventual consistency)
   - resource limits (file handles, ports, memory in a smaller CI runner)
3. **Find the variable that moves the rate to 0 or to 100%.** That variable is the cause or next to it.
4. **The fix removes the nondeterminism.** It does not wait it out. See the sleep entry in the catalogue below.

## "Works here, fails there"

Diff the environments systematically before theorising:

```bash
# Python: interpreter, resolved packages, env, config actually loaded
uv run python -VV
uv pip freeze > "${TMPDIR:-/tmp}/here.txt"        # compare with the same command there
# Readable only by you, and without anything that can carry a credential (URLs and DSNs embed passwords).
(umask 077; env | sort | grep -v -i -E 'token|secret|key|pass|pwd|auth|cred|cookie|session|_url|_uri|dsn|conn' \
  > "${TMPDIR:-/tmp}/env-here.txt")
uv run python -c "from app.settings import settings; print(settings.model_dump(exclude={'secrets'}))"
```
```bash
# .NET: SDK, runtime, resolved packages, environment name
dotnet --info
dotnet list package --include-transitive
echo $ASPNETCORE_ENVIRONMENT $DOTNET_ENVIRONMENT
```
Usual suspects, in rough order of frequency: a different resolved dependency version (no lockfile, or a lockfile
not honoured: `uv sync --locked`, `dotnet restore --locked-mode`); config precedence (env var overriding a file);
case-sensitive file systems; locale and timezone; CPU architecture of a native wheel or container image; data that
exists in one environment only; file permissions and the user the process runs as.

## Bisecting

```bash
git bisect start <bad> <good>          # e.g. HEAD v2.14.0
git bisect run ./scripts/bisect-check.sh
git bisect log > /tmp/bisect.log       # keep the record for the hand-off
git bisect reset
```
A check script that skips unbuildable commits instead of blaming them:
```bash
#!/usr/bin/env bash
set -u
uv sync --locked >/dev/null 2>&1 || exit 125      # cannot test this commit: skip
uv run pytest tests/test_export.py::test_csv_header -x -q
```
Exit codes for `git bisect run`: 0 good; 125 skip; 1 to 127 (except 125) bad; above 127 aborts the bisect.
Use `git bisect skip` by hand for a commit you know is untestable. When the history has merge commits from long
branches, `git bisect start --first-parent` keeps the search on trunk commits.

Bisecting works on things other than commits: halve a config file, a list of migrations, a set of enabled feature
flags, or a dependency upgrade (upgrade half the packages).

## Reading the installed source

**Python**
```bash
uv pip show <package>                                   # installed version and location
uv run python -c "import importlib.metadata as m; print(m.version('<dist-name>'))"
uv run python -c "import inspect, pkg.module as x; print(inspect.getsourcefile(x.Thing))"
uv run python -c "import inspect, pkg.module as x; print(inspect.signature(x.Thing.method))"
```
Then open that file and read the function, its defaults and what it raises. For behaviour that differs across
versions, read the project's changelog between the version you assumed and the one installed.

**.NET**
- Resolved versions: `dotnet list package --include-transitive`, or `obj/project.assets.json`.
- Source: step into it with Source Link enabled in the debugger; or open the package repository at the tag for the
  resolved version; or decompile `~/.nuget/packages/<id>/<version>/lib/<tfm>/<Assembly>.dll` with ILSpy
  (`ilspycmd`) when no source is published.
- XML docs ship next to the DLL (`<Assembly>.xml`) and state defaults and exceptions for that exact version.

## Brute-force fix catalogue

Each of these can be correct. Each needs a stated root cause and measurement before it is one.

| Change | What it usually hides | Ask first |
|---|---|---|
| Raise a timeout | A slow query, a missing index, N+1, a lock wait, a dead dependency | Where does the time go? (trace, `EXPLAIN ANALYZE`, profiler) |
| Add a sleep or delay | A race; asserting before the work completes | What signal says it is done? Await that. |
| Add a retry | A deterministic error; a non-idempotent call that will now run twice | Is this failure transient, and is the operation idempotent? |
| Raise memory, pool size or a queue limit | A leak, unbounded growth, connections not returned | What is holding the memory or the connections? |
| Widen a type (`Any`, `object`, `dynamic`, `!`) | A contract mismatch between producer and consumer | Which side is wrong about the shape? |
| Suppress a warning (`# type: ignore`, `noqa`, `#pragma warning disable`) | The bug the warning describes | What exactly does the warning say, and is it right? |
| Catch broader exceptions | A bug now reported as an expected failure (see `handling-errors`, ERR-1) | Which exception, from which call, and what is the handling? |
| Mark a test skip, flaky or xfail | A real defect in code or test | What is the nondeterminism? Who owns it, by when? |
| Pin or downgrade a dependency | A breaking change you have not adapted to | What changed in the changelog, and what is the forward fix? |
| Clear a cache or restart | Cache invalidation or state bug that will recur | What put the bad state there? |

**Sources:** git-bisect documentation, https://git-scm.com/docs/git-bisect ; Python `inspect` and
`importlib.metadata` docs, https://docs.python.org/3/library/inspect.html ; Microsoft, "Source Link",
https://learn.microsoft.com/dotnet/standard/library-guidance/sourcelink ; Böckeler, "The role of developer skills
in agentic coding", https://martinfowler.com/articles/exploring-gen-ai/13-role-of-developer-skills.html
