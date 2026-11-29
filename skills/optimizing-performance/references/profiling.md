# Measuring: which tool answers which question

Last verified: 2026-11-28. Assumes Python 3.12+ (3.15 for Tachyon), .NET 10, PostgreSQL 16+.

## Contents
- Pick the tool by the question
- Python CPU and wall time
- Python memory
- Python microbenchmarks
- .NET
- Finding N+1 and slow queries
- Load tests
- Reporting

## Pick the tool by the question

| Question | Python | .NET |
|---|---|---|
| Where does a request spend wall time across services? | traces (OTel) | traces (OTel) |
| Where does this process spend time, in production? | py-spy, Tachyon (`profiling.sampling`) | dotnet-trace, dotnet-counters |
| Why is memory growing? | memray, `tracemalloc` | dotnet-gcdump, dotnet-counters (GC heap) |
| How many queries does this request run? | SQLAlchemy event listener, `echo=True`, trace spans | EF Core logging, `DbCommandInterceptor`, trace spans |
| Why is this query slow? | `EXPLAIN (ANALYZE, BUFFERS)` | same |
| Is function A faster than B? | pytest-benchmark, `timeit` | BenchmarkDotNet |
| How does the service behave at 200 rps? | k6 or wrk2 at constant arrival rate | same |

Start from traces when the request crosses services; start from a sampling profiler when it doesn't. Don't
start from a microbenchmark.

## Python CPU and wall time

- **py-spy** (any version, production-safe sampling, attaches by PID):
  `py-spy record -o profile.svg --pid PID` (flame graph), `py-spy top --pid PID`, `py-spy dump --pid PID`
  (current stack of every thread, for hangs). Add `--idle` to include waiting threads; wall time matters for
  I/O-bound services.
- **Tachyon** (3.15+, `profiling.sampling`, PEP 799): `python -m profiling.sampling attach PID`,
  `python -m profiling.sampling run --flamegraph -o profile.html app.py`. `--mode wall` (default) includes I/O
  waits; `--mode cpu` shows only CPU. `--async-aware` reconstructs stacks across awaits, which is what you want
  for asyncio services. Attaching needs ptrace permission on Linux (root, `CAP_SYS_PTRACE`, or a relaxed
  `ptrace_scope`) and the same Python minor version as the target.
- **pyinstrument** for a single request or script in development; readable call trees.
- `cProfile` (now also `profiling.tracing`) is deterministic and has high overhead that distorts I/O-heavy code;
  prefer sampling.

## Python memory

- **memray**: `memray run -o out.bin app.py`, then `memray flamegraph out.bin`; `--native` for C extensions;
  `memray attach PID` for a live process. Use the leaks report (`memray flamegraph --leaks`) for growth.
- `tracemalloc` snapshots compared over time, when you can't install anything.
- Usual culprits: module-level dicts used as caches, `lru_cache` on methods (ruff B019), per-key locks or
  semaphores never removed, task sets that are added to but never discarded, large objects captured in closures,
  reading whole files or result sets.

## Python microbenchmarks

Only after a profile has pointed at a function.
```python
def test_parse_line(benchmark) -> None:          # pytest-benchmark
    result = benchmark(parse_line, SAMPLE_LINE)
    assert result.sku == "A-1"
```
Compare runs with `--benchmark-compare` and fail on regressions with `--benchmark-compare-fail=mean:10%`. Run on
quiet hardware; results from a shared CI runner are noisy.

## .NET

- `dotnet-counters monitor -p PID --counters System.Runtime,Microsoft.AspNetCore.Hosting`: CPU, GC heap size,
  allocation rate, gen0/1/2 counts, thread-pool queue length, request rate. First stop for "is it CPU, GC, or
  waiting".
- `dotnet-trace collect -p PID --profile cpu-sampling` (open in PerfView, Visual Studio or speedscope with
  `--format speedscope`).
- `dotnet-gcdump collect -p PID` for heap composition; compare two dumps for growth.
- BenchmarkDotNet for microbenchmarks: Release build, `[MemoryDiagnoser]`, a `Baseline`, and never run under a
  debugger. Check the benchmark into the repo with the change it justifies.
- EF Core: `LogTo(Console.WriteLine, LogLevel.Information)` or `EnableSensitiveDataLogging` only locally, to see
  generated SQL and spot N+1 and cartesian explosion.

## Finding N+1 and slow queries

Count queries per request in a test, and make the count constant as N grows:
```python
@contextmanager
def count_queries(engine: Engine) -> Generator[list[str]]:
    statements: list[str] = []
    def on_execute(conn, cursor, statement, params, context, executemany) -> None:
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)

async def test_orders_endpoint_query_count_is_constant(client, seed_orders, engine) -> None:
    for n in (1, 50):
        await seed_orders(customer_id=CID, count=n, items_each=3)
        with count_queries(engine.sync_engine) as statements:
            resp = await client.get(f"/customers/{CID}/orders")
        assert resp.status_code == 200
        assert len(statements) <= 3, statements
```
Then read the plan for each remaining query:
```sql
EXPLAIN (ANALYZE, BUFFERS) SELECT ... ;
```
Look for: `Seq Scan` on a large table with a selective filter, a big gap between estimated and actual rows
(stale statistics: `ANALYZE`), `Rows Removed by Filter` in the thousands, sorts spilling to disk, nested loops
over large inner sides. `pg_stat_statements` ranks queries by total time across the whole workload; start there
in production. Index changes go through `evolving-schemas` (DATA-2, DATA-5).

## Load tests

- Constant arrival rate (k6 `constant-arrival-rate`, `wrk2 -R`), never a fixed number of looping users (PERF-6).
- Production-shaped data: the large tenant, realistic payload sizes, realistic key distribution (hot keys exist).
- Warm up, then measure for long enough to see GC cycles, pool churn and cache expiry (minutes, not seconds).
- Watch the server too: pool wait time, DB active sessions, CPU, GC, thread-pool queue.
- Run the load generator on a different machine from the system under test.

## Reporting

Every performance change reports:
```text
Target:   p95 GET /customers/{id}/orders < 300 ms at 20 rps
Setup:    customer with 1,200 orders x 3 items; k6 constant-arrival-rate 20/s, 5 min, after 1 min warm-up
Before:   p50 640 ms, p95 2.4 s, p99 3.1 s; 412 queries/request
After:    p50 38 ms, p95 71 ms, p99 118 ms; 3 queries/request
Evidence: py-spy flame graph (81% in lazy loads); query-count test added
Not tried: response caching (not needed after the fix)
```

Sources: py-spy, https://github.com/benfred/py-spy ; Python `profiling.sampling` docs,
https://docs.python.org/3.15/library/profiling.sampling.html ; memray, https://bloomberg.github.io/memray/ ;
pytest-benchmark, https://pytest-benchmark.readthedocs.io/ ; .NET diagnostic tools,
https://learn.microsoft.com/dotnet/core/diagnostics/ ; BenchmarkDotNet, https://benchmarkdotnet.org/ ;
PostgreSQL, "Using EXPLAIN", https://www.postgresql.org/docs/current/using-explain.html
