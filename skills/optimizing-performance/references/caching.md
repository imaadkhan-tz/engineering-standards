# Caching without new bugs

Last verified: 2026-11-29.

## Contents
- Before adding a cache
- The checklist
- Keys
- Expiry and invalidation
- Stampede protection
- Negative caching and errors
- Surviving a cold cache
- In-process vs shared

## Before adding a cache

A cache is the last resort after the query, index and payload are right (PERF-5). Answer these first:
1. What is slow, by how much, measured how? (PERF-1)
2. Can the underlying operation be made fast enough instead?
3. How stale may the data be, in seconds, and who agreed to that? (Prices, permissions and balances usually: not
   at all, or very little.)
4. What happens to the dependency when the cache is empty?

## The checklist

Every cache has, written next to its definition:
- [ ] **TTL or invalidation** (or both). TTL alone bounds staleness; invalidation alone fails silently when an
      event is missed. Prefer a TTL as the safety net even with invalidation.
- [ ] **Staleness budget**: the maximum age the business accepts, and the TTL at or below it.
- [ ] **Scoped key**: includes tenant, and user or role when the value depends on authorization.
- [ ] **Version in the key**: `v2`, bumped when the cached shape changes, so a rollback or mixed deploy doesn't
      read an incompatible value (REL-6).
- [ ] **Size bound**: max entries or memory, with an eviction policy (LRU or similar).
- [ ] **Stampede protection** for hot keys.
- [ ] **Metrics**: hit rate, miss rate, evictions, load latency on miss.
- [ ] **Cold-start plan**: the system meets its SLO, or degrades by design, with the cache empty.

## Keys

```python
def report_key(tenant_id: TenantId, period: str, *, role: Role) -> str:
    return f"report:v2:{tenant_id}:{role}:{period}"
```
- Data visible per user or role: the user or role is in the key, or the cached value is filtered per request.
  A shared key for authorization-dependent data is a data leak (SEC-1).
- Normalise inputs (case, ordering of parameters) so equivalent requests share an entry.
- Never put secrets or raw personal data in keys; keys show up in monitoring and logs. Hash if needed.

## Expiry and invalidation

- TTL with jitter (`ttl * uniform(0.9, 1.1)`) so entries written together don't expire together.
- Invalidate on write by deleting the key after the database commit, not before (a reader between delete and
  commit re-caches the old value). Even then a race remains; the TTL bounds it.
- Event-driven invalidation (from the outbox, REL-8) for cross-service caches; still keep a TTL.
- HTTP caching (`Cache-Control`, `ETag`) for responses to clients is often the cheapest cache of all and needs no
  invalidation code.

## Stampede protection

When a hot key expires, every concurrent request misses and recomputes. Options, in order of preference:
1. **Single-flight (request coalescing):** one caller computes, the others await the same result.
2. **Stale-while-revalidate:** serve the expired value while one background refresh runs.
3. **Probabilistic early expiration (XFetch):** each reader refreshes early with a probability that rises as
   expiry nears.
4. **Leases (shared caches):** the cache hands one client a lease to fill the key; others wait or get stale data
   (the memcache approach at Facebook).

In-process single-flight in asyncio:
<!-- snippet: single-flight -->
```python
import asyncio
from collections.abc import Awaitable, Callable

class SingleFlight[K, V]:
    """Concurrent callers for one key share one computation."""

    def __init__(self) -> None:
        self._inflight: dict[K, asyncio.Future[V]] = {}

    async def do(self, key: K, fn: Callable[[], Awaitable[V]]) -> V:
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(fn())        # a task owned by no caller
            self._inflight[key] = task
            task.add_done_callback(lambda done: self._forget(key, done))
        # Every caller, the first included, waits through a shield: cancelling one caller ends only
        # its own wait, never the shared computation the others are waiting for.
        return await asyncio.shield(task)

    def _forget(self, key: K, done: asyncio.Future[V]) -> None:
        if self._inflight.get(key) is done:
            del self._inflight[key]                   # never let the dict grow (PERF-7)
        if not done.cancelled():
            done.exception()  # mark it retrieved: waiters still get it; with none left, nobody needs it
```
Running `fn` inline in the first caller's task looks simpler, but then cancelling that caller (a client
disconnect, its own timeout) cancels the computation and hands `CancelledError` to every healthy waiter.
Because no caller can cancel the shared task, `fn` needs its own deadline (CONC-5).

Single-flight is per process. Across instances, use a short lock in the shared cache under its own key
(`SET lock:{key} <token> NX PX 5000`, released with a compare-and-delete script so only the holder of the
token deletes it) or stale-while-revalidate. In .NET, `HybridCache` (Microsoft.Extensions.Caching.Hybrid)
provides per-process stampede protection plus a distributed second level.

## Negative caching and errors

- Cache "not found" briefly (seconds) to protect against repeated lookups of missing keys, but never longer than
  the time in which the thing could be created.
- Never cache errors or timeouts as values. A cached failure turns a 2-second blip into a 5-minute outage.
- Validate data from the cache like any other untrusted input if the cache is shared with other services.

## Surviving a cold cache

A cache with a 99% hit rate means the database sees 1% of traffic. After a deploy, a cache flush or a failover,
it sees 100%. If it can't take that, the cache has become a load-bearing dependency and its failure is an
outage.
- Load test with the cache disabled, or at least with it cold.
- Warm critical keys before taking traffic (readiness waits for warm-up, REL-5), or ramp traffic gradually.
- Combine with load shedding (REL-3) so a cold start degrades instead of collapsing.
- Alert on hit rate dropping, not just on cache availability.

## In-process vs shared

| | In-process (`cachetools.TTLCache`, `IMemoryCache`) | Shared (Redis, `IDistributedCache`, `HybridCache` L2) |
|---|---|---|
| Latency | nanoseconds | a network round trip |
| Consistency across instances | each instance has its own copy and expiry | one copy |
| Memory | multiplied by instances; must be bounded | central |
| Failure mode | none extra | another dependency: needs timeouts (REL-1) and a decision when it's down |

Default to in-process for small, hot, read-mostly data with a short TTL. Use a shared cache when the computation
is expensive enough that recomputing per instance matters, or when invalidation must be consistent. A shared
cache call needs a tight timeout and, on failure, falls through to the source (counted), not an error page.

Sources: AWS Builders' Library, "Caching challenges and strategies",
https://aws.amazon.com/builders-library/caching-challenges-and-strategies/ ; Nishtala et al., "Scaling Memcache at
Facebook", https://www.usenix.org/system/files/conference/nsdi13/nsdi13-final170_update.pdf ; Vattani et al.,
"Optimal Probabilistic Cache Stampede Prevention", VLDB 2015 ; Microsoft, "HybridCache library in ASP.NET Core",
https://learn.microsoft.com/aspnet/core/performance/caching/hybrid ; RFC 9111 (HTTP Caching),
https://www.rfc-editor.org/rfc/rfc9111
