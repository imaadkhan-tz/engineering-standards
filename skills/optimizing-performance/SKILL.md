---
name: optimizing-performance
description: Use when something is slow, uses too much memory or CPU, or times out under load, when asked to make code faster, and when adding caching, connection pools, batching, pagination, streaming, or new infrastructure for performance reasons. Also use when reviewing a change that claims to improve performance.
---

# Optimizing performance

Most slow backend code is slow for one boring reason, and it is rarely the one that looks slow when
reading the code. It is the query run once per row, the missing index, the call made in a loop instead
of a batch, the 20 MB payload, the pool waiting on itself. Agents and engineers both reach for the
visible things instead: a list comprehension, a faster JSON library, a cache in front of everything.
That work is usually noise, and a cache added without a staleness budget or tenant-scoped keys adds
correctness bugs to the performance bug. Measure first, fix the biggest thing the measurement shows, and
prove the change with before and after numbers at the percentile users feel.

## When to use
- A request, job or query is slow, times out, or got slower after a change.
- Memory grows over time, CPU is high, or the service falls over under load.
- Someone asks to "make it faster", "optimise", or "speed up" code.
- Adding a cache, changing pool sizes, adding PgBouncer, batching, pagination or streaming.
- Proposing a new service, queue, replica or datastore to solve a performance problem.

## When not to use
- Correctness of concurrent code: `writing-concurrent-code`. Index design and query plans as schema work:
  `evolving-schemas` (DATA-5, DATA-7). This skill decides what to measure and what to fix first.
- Overload protection (shedding, bounded queues): `building-reliable-services` (REL-3).

## Process
1. **State the target.** Write down the metric, the percentile and the number: "p95 of `GET /orders` under
   50 rps is 2.4 s; target under 300 ms". Done when the goal is a percentile at a load, not "faster".
2. **Reproduce and measure the baseline.** Run the slow path with realistic data volume (the customer with
   5,000 orders, not the fixture with 3). Done when you have a baseline number from a run in this session
   and the command that produced it.
3. **Find where the time goes.** Profile or trace before changing code: a sampling profiler, a trace
   waterfall, query counts and `EXPLAIN (ANALYZE, BUFFERS)`. Done when you can name the top cost with
   evidence (a flame graph frame, a span, a query count that grows with N, a plan with a sequential scan).
4. **Fix the biggest cost, one change at a time.** Prefer the structural wins first: N+1, missing index,
   unbatched calls, oversized payloads, unbounded reads (PERF-5). Done when one change is made and its
   correctness tests still pass.
5. **Re-measure the same way.** Done when you have the after number from the same command, data and load,
   and the improvement is larger than run-to-run noise.
6. **Lock it in.** Add a guard that fails if it regresses: a query-count assertion, a benchmark with a
   threshold, a test on payload size. Done when the guard fails on the old code.
7. **Report.** Done when the hand-off states target, before, after, the method, and what you did not try.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- PERF-1: Measure before optimising, change one thing at a time, and attach before and after numbers.
- PERF-5: Fix the structural costs first: N+1 queries, missing indexes, unbatched calls, oversized payloads.
- PERF-2: Report and target percentiles at a stated load, never averages.
- PERF-6: Load-test at a constant arrival rate so coordinated omission doesn't hide the tail.
- PERF-3: Give every cache a TTL or invalidation, a staleness budget, tenant-scoped keys, stampede protection, a size bound, and survive it being empty.
- PERF-4: Size connection pools small and by measurement; one client or engine per process.
- PERF-7: Stream and paginate large data, and bound every in-memory collection that grows.
- PERF-8: Prove a single well-tuned node is insufficient before distributing.
- PERF-9: Use low-level techniques (Span, ArrayPool, ValueTask, C extensions) only where a profile shows the cost.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "I can see what's slow from the code." | Intuition about hot spots is wrong often enough that every profiling guide starts with "measure". The loop you see is rarely the I/O you don't. |
| "A list comprehension / orjson / caching the property will help." | Possibly by microseconds, on a request that spends seconds in 400 queries. Fix the 95% first. |
| "Let's add a cache." | A cache hides the slow path until it is cold, then the slow path takes the service down. It also adds staleness and cross-tenant leaks. Fix the query; cache only with a budget. |
| "The average went down." | Users feel the tail. A change that improves the mean and worsens p99 made things worse for your most active users. |
| "More connections means more throughput." | Past a small number the database spends its time context-switching and contending on locks. Smaller pools are often faster. |
| "We'll need to scale anyway, let's add a queue and a second service." | A well-indexed Postgres on one node handles more than most products ever need. Distribution adds failure modes; it needs a measured reason. |
| "The benchmark showed 3x." | A microbenchmark of the function, on a warm cache, in a debug build, with 10 rows, is not the endpoint under load. Measure the real path. |
| "It's fast on my machine." | Your machine has 20 rows and no concurrency. Reproduce with production-sized data. |

## Red flags
- A diff titled "perf" or "optimise" with no numbers in the description.
- A `for` loop over ORM results that touches a relationship or issues a query per item; `await` inside a loop over ids.
- `.all()` / `ToListAsync()` on an unbounded query; `SELECT *` feeding an endpoint that returns three fields.
- `@lru_cache` / `@cache` on a method (ruff B019), or a module-level dict used as a cache with no bound or TTL.
- A cache key without the tenant or user id on data that varies by tenant or user.
- A cache added with no TTL, no invalidation path, or no metric for hit rate.
- `pool_size=100`, `Max Pool Size=500`, or pool sizes raised to "fix" timeouts.
- Latency reported as a mean; a load test with a fixed number of looping virtual users and no arrival rate.
- `Span<T>`, `stackalloc`, `ArrayPool`, Cython, or a hand-rolled serializer with no profile attached.
- "Add Redis/Kafka/a read replica" proposed before the query plan has been read.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "This was the bottleneck." | A profile, trace or query count from this session showing it dominates. | Reading the code. |
| "It's faster." | Before and after at the same percentile, data size and load, from the same command, with the noise range. | One run each; a mean; a microbenchmark of a helper. |
| "The N+1 is fixed." | A test that asserts the query count is constant as N grows (or the logged SQL showing one query). | The page loads quickly locally. |
| "The cache is safe." | TTL or invalidation in code, tenant in the key, a test for invalidation, and a cold-cache load test or argument. | Hit rate is high. |
| "The pool size is right." | Pool wait time and DB-side active connections under load, before and after. | A formula alone. |

## References
- [references/rules.md](references/rules.md): full entries for PERF-1 to PERF-9 with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/profiling.md](references/profiling.md): which profiler or tool for which question (py-spy, Tachyon, memray, pyinstrument, dotnet-trace, dotnet-counters, BenchmarkDotNet, pytest-benchmark, k6, wrk2), finding N+1, reading plans. Open before measuring anything.
- [references/caching.md](references/caching.md): the cache checklist, invalidation, keys, stampede protection, negative caching, cold starts. Open when adding or reviewing a cache.
- [references/pooling.md](references/pooling.md): pool sizing, the HikariCP formula and its limits, PgBouncer caveats, HTTP client pools. Open when touching pool settings or connection errors.
