# Performance rules: full entries

Last verified: 2026-11-28. Assumes Python 3.12+ (3.15 current), SQLAlchemy 2.x, PostgreSQL 16+, .NET 10,
EF Core 10.

## Contents
- PERF-1 Measure first; before and after numbers
- PERF-2 Percentiles at a stated load
- PERF-3 Caches with budgets, scoped keys and stampede protection
- PERF-4 Small, measured pools; one client per process
- PERF-5 Structural costs first
- PERF-6 Constant-arrival-rate load tests
- PERF-7 Stream, paginate, bound memory
- PERF-8 No premature distribution
- PERF-9 Low-level techniques only on a profile

---

### PERF-1 · MUST · Measure before optimising, change one thing at a time, and attach before and after numbers
**Why:** Guessed optimisations mostly land on code that wasn't the bottleneck, add complexity, and sometimes
make things slower. Without a baseline nobody can tell whether a change helped, and several changes at once
make it impossible to know which one did. Knuth's line is usually quoted half: "We should forget about small
efficiencies, say about 97% of the time: premature optimization is the root of all evil. Yet we should not
pass up our opportunities in that critical 3%." Measurement is how you find the 3%.

**Bad / good:**
```text
Bad:  "Optimised the orders endpoint: switched to orjson, used list comprehensions, cached the serializer."
Good: "GET /customers/{id}/orders, customer with 1,200 orders, 20 rps constant arrival, 5 min:
       before p50 640 ms, p95 2.4 s (412 queries per request; py-spy: 81% in SQLAlchemy lazy loads).
       Change: selectinload(Order.items) and a covering index on order_items(order_id).
       after p50 38 ms, p95 71 ms (3 queries). Guard: test asserts <= 3 queries for 1 and 500 orders."
```
**Enforced by:** review: a performance change without numbers is not reviewable.

**Doesn't apply when:** the fix is a known defect class with direct evidence (an N+1 visible in the SQL log, an
unbounded query). Fix it, but still record the before and after.

**Source:** Knuth, "Structured Programming with go to Statements", *Computing Surveys* 6(4), 1974; Gregg,
*Systems Performance* 2nd ed., methodology chapter; Gregg, "The USE Method", https://www.brendangregg.com/usemethod.html

---

### PERF-2 · MUST · Report and target percentiles at a stated load, never averages
**Why:** Latency distributions are long-tailed. A mean of 90 ms can hide a p99 of 3 s. At fan-out the tail
dominates: Dean and Barroso show that if one server in a hundred is slow (1 s at p99), a request that fans out
to 100 servers is slow 63% of the time. Latency also depends on load, so a number without the load it was
measured at means little.

**Bad / good:**
```text
Bad:  "Average response time improved from 180 ms to 120 ms."
Good: "At 200 rps: p50 42 -> 40 ms, p95 310 -> 95 ms, p99 1.9 s -> 160 ms, max 3.1 s -> 410 ms."
```
Compute percentiles from histograms or raw samples, never by averaging per-instance percentiles.

**Enforced by:** review; dashboards built on histograms (OBS-4).

**Doesn't apply when:** throughput-bound batch jobs, where total wall time and rows per second are the metric.

**Source:** Dean and Barroso, "The Tail at Scale", *CACM* 56(2), 2013, https://research.google/pubs/the-tail-at-scale/

---

### PERF-3 · MUST · Give every cache a TTL or invalidation, a staleness budget, tenant-scoped keys, stampede protection and a size bound, and survive it being empty
**Why:** Each missing property is a production incident pattern. No TTL or invalidation: users see stale
prices for hours. Keys without tenant or user: one customer sees another's data. No stampede protection: a
hot key expires and a thousand requests hit the database at once. No size bound: the process runs out of
memory. A system that cannot run with an empty cache goes down on every deploy or cache restart, because the
cache has quietly become load-bearing.

**Bad / good:**
```python
# Bad: global key, no TTL, unbounded, stampedes on miss, leaks across tenants.
_cache: dict[str, Report] = {}
async def get_report(tenant_id: TenantId, period: str) -> Report:
    if period not in _cache:
        _cache[period] = await build_report(tenant_id, period)
    return _cache[period]

# Good: scoped key, TTL within the stated staleness budget, bounded, single-flight on miss.
REPORT_STALENESS = timedelta(minutes=5)          # product-approved: dashboards may lag 5 minutes

async def get_report(tenant_id: TenantId, period: str) -> Report:
    key = f"report:v2:{tenant_id}:{period}"
    return await cache.get_or_compute(key, lambda: build_report(tenant_id, period),
                                      ttl=REPORT_STALENESS, jitter=0.1)   # coalesces concurrent misses
```
The full checklist and implementations are in [caching.md](caching.md).

**Enforced by:** review; ruff `B019` catches `lru_cache` on methods (a memory leak); `security-reviewer` for
cross-tenant keys.

**Doesn't apply when:** memoising a pure function of its arguments with a small, bounded domain
(`functools.cache` on a function that parses a fixed set of config keys).

**Source:** AWS Builders' Library, "Caching challenges and strategies",
https://aws.amazon.com/builders-library/caching-challenges-and-strategies/ ; Nishtala et al., "Scaling
Memcache at Facebook" (NSDI 2013, leases), https://www.usenix.org/system/files/conference/nsdi13/nsdi13-final170_update.pdf ;
Vattani, Chierichetti, Lowenstein, "Optimal Probabilistic Cache Stampede Prevention" (VLDB 2015)

---

### PERF-4 · SHOULD · Size connection pools small and by measurement; one client or engine per process
**Why:** A database can do a limited amount of work at once (roughly its cores plus I/O concurrency). Past that,
extra connections queue inside the database instead of in your pool, adding context switching and lock
contention, so throughput falls and latency rises. Multiplied by instances, large pools also exhaust
`max_connections`. Creating a client or engine per request throws away pooling altogether.

**Bad / good:**
```python
# Bad: an engine per request, and a pool sized by hope. 20 pods x 100 = 2,000 connections.
async def handler() -> None:
    engine = create_async_engine(DSN, pool_size=100)

# Good: one engine per process, a small pool, a bounded wait, totals checked against the server.
engine = create_async_engine(DSN, pool_size=10, max_overflow=5, pool_timeout=2, pool_pre_ping=True)
# 20 pods x 15 = 300 <= max_connections (500) minus admin/migration headroom.
```
Start from HikariCP's heuristic, `connections = (core_count × 2) + effective_spindle_count`, for the database
server as a whole, divide it across instances, then adjust by measuring pool wait time and database-side
active sessions under load. Details and PgBouncer caveats in [pooling.md](pooling.md).

**Enforced by:** review.

**Doesn't apply when:** long-running analytical queries on a separate pool sized for that workload.

**Source:** HikariCP, "About Pool Sizing", https://github.com/brettwooldridge/HikariCP/wiki/About-Pool-Sizing ;
Microsoft, "HttpClient guidelines for .NET", https://learn.microsoft.com/dotnet/fundamentals/networking/http/httpclient-guidelines

---

### PERF-5 · MUST · Fix the structural costs first
**Why:** The large wins in backend code are almost always in I/O: queries per request that grow with the data
(N+1), sequential scans for lack of an index, one network call per item instead of a batch, payloads ten times
larger than needed, reading a whole table to return a page. These are orders of magnitude; micro-optimisations
in Python or C# code are percentages.

**Bad / good:**
```python
# Bad: 1 + N queries (and 1 + N + N*M with a nested relationship).
orders = (await session.scalars(select(Order).where(Order.customer_id == cid))).all()
return [OrderOut(id=o.id, items=[ItemOut.model_validate(i) for i in o.items]) for o in orders]  # lazy load per order

# Good: a fixed number of queries regardless of N, only the columns needed, bounded.
stmt = (select(Order).where(Order.customer_id == cid)
        .options(selectinload(Order.items).load_only(Item.sku, Item.qty, Item.price_minor))
        .order_by(Order.created_at.desc()).limit(page_size))
orders = (await session.scalars(stmt)).all()
```
```csharp
// Good: projection, no tracking, split query for multiple collections.
var orders = await db.Orders.AsNoTracking().Where(o => o.CustomerId == cid)
    .OrderByDescending(o => o.CreatedAt).Take(pageSize)
    .Select(o => new OrderDto(o.Id, o.Items.Select(i => new ItemDto(i.Sku, i.Qty)).ToList()))
    .ToListAsync(ct);
```
Order of suspicion: query count per request, query plans (`EXPLAIN (ANALYZE, BUFFERS)`), calls in loops,
payload size, serialisation, then CPU in your own code. Guard the fix with a query-count test (DATA-7).

**Enforced by:** `data-reviewer` agent; query-count assertions in tests; SQLAlchemy `lazy="raise"`.

**Doesn't apply when:** the profile shows CPU in your own code dominates (parsing, a quadratic algorithm). Fix
the algorithm then.

**Source:** SQLAlchemy, "Relationship Loading Techniques",
https://docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html ; EF Core, "Efficient Querying",
https://learn.microsoft.com/ef/core/performance/efficient-querying ; Winand, *Use The Index, Luke*,
https://use-the-index-luke.com/

---

### PERF-6 · SHOULD · Load-test at a constant arrival rate so coordinated omission doesn't hide the tail
**Why:** A closed-loop load generator (N virtual users, each sending the next request after the previous
returns) slows down when the server slows down. The stall that would have hit a thousand real users hits one
virtual user once, so the reported p99 looks fine while real users suffer. Gil Tene named this coordinated
omission. Open-model tools send at a fixed rate regardless of response time.

**Bad / good:**
```javascript
// Bad: closed model; throughput drops to match the server and hides stalls.
export const options = { vus: 50, duration: "5m" };

// Good: k6 open model at a fixed arrival rate, with thresholds on percentiles.
export const options = {
  scenarios: { orders: { executor: "constant-arrival-rate", rate: 200, timeUnit: "1s",
                         duration: "5m", preAllocatedVUs: 100, maxVUs: 500 } },
  thresholds: { http_req_duration: ["p(95)<300", "p(99)<800"], http_req_failed: ["rate<0.001"] },
};
```
`wrk2 -R 200` does the same for simple HTTP. Use production-like data volumes, warm up before measuring, and
run long enough to see GC and pool behaviour.

**Enforced by:** review of load-test configuration.

**Doesn't apply when:** you are measuring maximum throughput deliberately (a saturation test), and you report it
as throughput, not latency.

**Source:** Tene, "How NOT to Measure Latency", https://www.youtube.com/watch?v=lJ8ydIuPFeU ; k6 docs,
"Constant arrival rate", https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/ ;
wrk2, https://github.com/giltene/wrk2

---

### PERF-7 · MUST · Stream and paginate large data, and bound every in-memory collection that grows
**Why:** Loading a whole result set, file or response into memory works in development and fails in production
when one tenant has a million rows: memory spikes, GC pauses, the pod is OOM-killed and takes in-flight requests
with it. Slow leaks come from collections that only grow: module-level dicts used as caches, per-key locks never
removed, `lru_cache` on methods holding every instance alive, tasks or closures retaining large objects.

**Bad / good:**
```python
# Bad: whole table into memory, then into one response.
rows = (await session.execute(select(Event))).scalars().all()
return [EventOut.model_validate(r) for r in rows]

# Good: keyset pagination for APIs (API-5) ...
stmt = select(Event).where(Event.id > after).order_by(Event.id).limit(min(limit, 500))
# ... and server-side streaming for exports, on a session the generator owns.
async def export_events(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[bytes]:
    async with sessions() as session:
        result = await session.stream_scalars(select(Event).execution_options(yield_per=1_000))
        async for event in result:
            yield EventOut.model_validate(event).model_dump_json().encode() + b"\n"
```
```csharp
// Good: IAsyncEnumerable streams rows without buffering the whole set.
app.MapGet("/export", (AppDbContext db) => db.Events.AsNoTracking().OrderBy(e => e.Id).AsAsyncEnumerable());
```
Streaming trades memory for a held connection: the cursor keeps one pooled connection and one transaction (with
its snapshot) open for as long as the client takes to download, so a slow client pins a pool slot and holds back
vacuum. Open the session inside the generator, because a request-scoped session is closed before a streaming body
runs. For slow clients or very large exports, read keyset pages, each in its own short transaction, or write the
file to object storage and return a link (API-6).

Bound in-memory structures: `cachetools.TTLCache(maxsize=..., ttl=...)` instead of a dict; `functools.lru_cache`
only on module-level functions with a `maxsize`.

**Enforced by:** ruff `B019` (`lru_cache` on methods); `data-reviewer` agent for unbounded queries; memray or
`dotnet-gcdump` when memory grows.

**Doesn't apply when:** the collection is bounded by construction and small (an enum's values, a fixed config).

**Source:** SQLAlchemy, "Fetching Large Result Sets with Yield Per",
https://docs.sqlalchemy.org/en/20/orm/queryguide/api.html#fetching-large-result-sets-with-yield-per ; ruff
`B019`, https://docs.astral.sh/ruff/rules/cached-instance-method/

---

### PERF-8 · SHOULD · Prove a single well-tuned node is insufficient before distributing
**Why:** Adding a cache cluster, a queue, a read replica or a new service for performance adds network hops,
consistency problems, failure modes and operational cost, and often doesn't help because the bottleneck was a
query. A single PostgreSQL instance with the right indexes serves far more traffic than most products reach.

**Bad / good:**
```text
Bad:  "Search is slow, so we'll move it to a separate service with Elasticsearch and a Kafka sync."
Good: "Search p95 is 1.8 s. EXPLAIN shows a sequential scan on 4M rows for ILIKE '%term%'.
       A pg_trgm GIN index brings it to 40 ms at current volume (measured). Revisit at 50M rows."
```
**Enforced by:** review; `/standards:adr` for any new infrastructure, with the measurements attached.

**Doesn't apply when:** the reason is not performance (isolation, compliance, a team boundary), or the
measurement already shows a single node at its limit after tuning.

**Source:** McKinley, "Choose Boring Technology", https://mcfunley.com/choose-boring-technology ; Kleppmann,
*Designing Data-Intensive Applications*, ch. 1 (scalability is about a specific load).

---

### PERF-9 · SHOULD · Use low-level techniques only where a profile shows the cost
**Why:** `Span<T>`, `stackalloc`, `ArrayPool<T>`, `ValueTask`, unsafe code, Cython or a custom serializer
make code harder to read and easier to get wrong (pooled buffers returned twice, `ValueTask` awaited twice,
spans escaping their stack frame). They pay off only on hot paths where allocation or CPU is the measured cost.

**Bad / good:**
```csharp
// Bad: ArrayPool in a request handler that runs 10 times a minute, with no profile.
// Good: in a parser that BenchmarkDotNet and dotnet-counters show allocating 2 GB/min of gen0 garbage,
//       with a benchmark checked in that shows the before and after.
[MemoryDiagnoser]
public class ParserBenchmarks
{
    [Benchmark(Baseline = true)] public Record ParseString() => Parser.ParseAllocating(Line);
    [Benchmark] public Record ParseSpan() => Parser.ParseSpan(Line.AsSpan());
}
```
**Enforced by:** review: require the profile or benchmark in the PR.

**Doesn't apply when:** library code on a known hot path where the idiom is standard (`Span`-based overloads in a
parsing library).

**Source:** BenchmarkDotNet, https://benchmarkdotnet.org/ ; Microsoft, "Memory and span-related types",
https://learn.microsoft.com/dotnet/standard/memory-and-spans/ ; Toub, "Understanding the Whys, Whats, and Whens
of ValueTask", https://devblogs.microsoft.com/dotnet/understanding-the-whys-whats-and-whens-of-valuetask/
