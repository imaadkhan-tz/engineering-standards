# Timeouts, deadlines, retries and idempotency

Last verified: 2026-11-29. Assumes Python 3.12+, httpx 0.28+, stamina 26.x, .NET 10,
Microsoft.Extensions.Http.Resilience (Polly v8 underneath).

## Contents
- Library defaults you must override
- Choosing timeout values
- Deadline propagation
- The retry decision table
- Backoff and jitter
- Retry budgets
- Idempotency keys on outbound calls
- Python: stamina configuration
- .NET: the standard resilience handler
- Testing the policy

## Library defaults you must override

| Client | Default | Problem |
|---|---|---|
| `requests` | no timeout | a stuck server holds the worker forever |
| `httpx` | 5 s on each of connect, read, write, pool | a read timeout is per chunk of inactivity, not total; a slow drip never trips it |
| `aiohttp` | `ClientTimeout(total=300)` | 5 minutes, far beyond any request budget |
| `.NET HttpClient` | `Timeout = 100 s` | longer than most callers wait; also hides the per-attempt timeout once resilience is added |
| `AddStandardResilienceHandler` | 30 s total, 10 s per attempt, 3 retries **on all methods** | retries POST |
| `stamina.retry` | 10 attempts, 45 s total | too many for a request path |
| SQLAlchemy / asyncpg | no statement timeout | a bad plan runs until Postgres or the client gives up |
| Npgsql | `Command Timeout=30` s | usually fine for OLTP, too short for a report, too long for a hot path |

Per-phase timeouts (connect, read) do not bound the total time of a call. Wrap the whole operation,
retries included, in a total deadline: `asyncio.timeout(...)` in Python, the resilience pipeline's
`TotalRequestTimeout` or a linked `CancellationTokenSource` in .NET. Set database statement timeouts at the
role or session (`SET statement_timeout`) so they apply even when a caller forgets.

## Choosing timeout values

1. Measure the dependency's latency distribution under normal load (its own metrics, or a trace query).
2. Pick an acceptable rate of spurious timeouts, say 0.1%, and read the matching percentile: p99.9.
   That is the per-attempt timeout.
3. Add a small connect timeout (hundreds of ms inside a region). Connect failures are fast in practice;
   waiting long for them is waiting on a dead host.
4. Check the sum: `attempts × attempt_timeout + total backoff ≤ caller's remaining budget`. If it doesn't
   fit, reduce attempts before raising the caller's timeout.
5. Write the numbers down next to the client configuration with where they came from.

If you have no latency data yet, say so, pick a conservative value from the SLO budget, and add the
histogram that will tell you (OBS-4).

## Deadline propagation

A timeout per hop is not enough. If the edge gives a request 2 s and each of three hops has its own 2 s
timeout, the bottom hop keeps working long after the user has gone. Pass the remaining budget down and stop
work that has no time left.

<!-- snippet: rel-1-deadline-header -->
```python
@dataclass(frozen=True, slots=True)
class Deadline:
    at: float  # time.monotonic() value

    @classmethod
    def within(cls, seconds: float) -> "Deadline":
        return cls(time.monotonic() + seconds)

    def remaining(self, cap: float | None = None) -> float:
        left = self.at - time.monotonic()
        if left <= 0:
            raise DeadlineExceeded()
        return min(left, cap) if cap is not None else left

    def downstream_header(self, margin: float = 0.05) -> dict[str, str]:
        """The budget for the next hop: what is left minus a margin for our own work."""
        budget_ms = int((self.remaining() - margin) * 1000)
        if budget_ms <= 0:                 # less than the margin left: don't send "-30", fail now
            raise DeadlineExceeded()
        return {"x-request-timeout-ms": str(budget_ms)}

# At the edge: deadline = Deadline.within(ROUTE_BUDGET_S), or a trusted caller's header, capped.
# Before each hop: await client.get(url, headers=deadline.downstream_header())
```
Use gRPC deadlines where you use gRPC; they propagate natively. In ASP.NET Core, `HttpContext.RequestAborted`
fires on client disconnect; add `CancelAfter` on a linked token source for the budget, and flow that token
through every call (CONC-5). Never trust a deadline header from an untrusted client without capping it, and
parse an incoming one defensively: a non-number is ignored (use the route budget), zero or less means the
caller has already given up.

## The retry decision table

| Outcome | Retry? | Notes |
|---|---|---|
| Connection refused / reset before the request was sent | yes | safe for any method |
| Timeout after the request was sent | only if idempotent or keyed | the server may have acted |
| 408, 502, 503, 504 | yes, if idempotent or keyed | |
| 429 | yes, after `Retry-After` | if `Retry-After` exceeds the budget, fail now |
| 409 on an idempotency key in use | yes, briefly | the original attempt is still running |
| Other 4xx | no | the request is wrong; retrying repeats it |
| 500 | judgment | often a bug; retry once at most, and only if idempotent |
| Unknown exception type | no | a bug; let it reach the boundary |
| Postgres `40001` / `40P01` (serialization failure, deadlock) | yes, the whole transaction | retry at the unit of work, not the statement |

## Backoff and jitter

Formulas from Brooker's comparison, with `base` the first delay and `cap` the maximum:
- **Full jitter (default):** `sleep = uniform(0, min(cap, base * 2**attempt))`.
- **Decorrelated jitter:** `sleep = min(cap, uniform(base, prev_sleep * 3))`.
- **Equal jitter:** half fixed, half random. It lost in his simulation; don't use it.
- **No jitter:** never. Clients that failed together retry together.

Full and decorrelated jitter were close; Brooker notes full jitter does less work and takes slightly longer.
stamina adds random jitter on top of an exponential delay, which is fine for request paths.

## Retry budgets

Per-request caps don't stop a fleet of clients from tripling load during an outage. A retry budget limits
retries to a fraction of requests per client.

```python
class RetryBudget:
    """Token bucket: each success earns `ratio` tokens, each retry spends one. Thread-unsafe; one per event loop."""

    def __init__(self, ratio: float = 0.1, max_tokens: float = 10.0) -> None:
        self._ratio, self._max, self._tokens = ratio, max_tokens, max_tokens

    def record_success(self) -> None:
        self._tokens = min(self._max, self._tokens + self._ratio)

    def try_spend(self) -> bool:
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return True
        return False
```
With `ratio=0.1`, retries stay near 10% of successful traffic once the bucket drains, matching the SRE book's
per-client figure. Brooker's caveat: many short-lived clients each start with a full bucket, so in serverless
or high-churn fleets the budget is weaker; keep per-request caps too. gRPC has this built in as retry
throttling (`retryThrottling` in the service config). In .NET, the circuit breaker in the standard handler is
the nearest built-in equivalent.

## Idempotency keys on outbound calls

- Derive the key from a record committed before the first attempt (`payment-attempt-{id}`), one record per
  logical attempt. It survives process restarts and queue redelivery, and a deliberate new attempt (another
  card after a decline) gets a new key instead of replaying the old outcome.
- Send the same key with the same parameters on every attempt. Changing the amount under the same key is a
  different operation and providers reject it.
- Know the provider's retention: Stripe may prune keys once they are at least 24 hours old, so a retry days
  later is a new request. Reconcile long-delayed retries by querying for your reference first.
- If the provider has no idempotency support, don't auto-retry writes. Record the attempt, query the provider
  by your own reference on uncertainty, then decide.
- For endpoints you expose, see `designing-apis` (API-3): store the key and response atomically with the effect.

## Python: stamina configuration

```python
import stamina

def _transient(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {408, 429, 502, 503, 504}
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError))

@stamina.retry(on=_transient, attempts=3, timeout=4.0, wait_initial=0.2, wait_max=2.0)
async def get_inventory(client: httpx.AsyncClient, sku: str) -> Inventory:
    resp = await client.get(f"/v1/inventory/{sku}")
    resp.raise_for_status()
    return Inventory.model_validate_json(resp.content)
```
- `on` is required; pass a predicate when status codes matter.
- `timeout` caps total time across attempts; keep it inside the REL-1 budget.
- In tests: `stamina.set_testing(True, attempts=...)` removes waits; assert attempt counts with a fake transport
  (`httpx.MockTransport`).
- stamina emits structlog, logging and Prometheus instrumentation if those are installed; name the retried
  operation with a stable name, never a per-request id (cardinality, OBS-5).

## .NET: the standard resilience handler

Pipeline order, outermost first, with defaults: rate limiter (1,000 permits, queue 0) → total timeout (30 s) →
retry (3 retries, exponential, jitter, 2 s base) → circuit breaker (10% failure ratio, 100 minimum throughput,
30 s sampling, 5 s break) → attempt timeout (10 s).

```csharp
builder.Services.AddHttpClient<InventoryClient>(c => c.BaseAddress = new("https://inventory.internal"))
    .AddStandardResilienceHandler(o =>
    {
        o.AttemptTimeout.Timeout = TimeSpan.FromSeconds(1);
        o.TotalRequestTimeout.Timeout = TimeSpan.FromSeconds(4);
        o.Retry.MaxRetryAttempts = 2;
        o.Retry.DisableForUnsafeHttpMethods();       // POST, PATCH, PUT, DELETE, CONNECT
        o.CircuitBreaker.SamplingDuration = TimeSpan.FromSeconds(10); // must be >= 2x attempt timeout
    });
```
- One typed client per dependency, so pools and breakers are separate (REL-10).
- For a keyed write that should retry, give it its own client or pipeline without `DisableForUnsafeHttpMethods`,
  and add the `Idempotency-Key` header in a `DelegatingHandler` or at the call site from the operation's key.
- Leave `HttpClient.Timeout` at infinite or larger than the total timeout so it does not pre-empt the pipeline.
- Pass the caller's `CancellationToken` to every call.

## Testing the policy

Write these tests whenever you add or change a policy:
1. A 400 response is attempted exactly once.
2. A 503 then 200 succeeds with two attempts.
3. A persistent 503 stops at the cap and raises a typed `DependencyUnavailable`.
4. A slow server trips the total deadline at the expected time, not after `attempts × timeout`.
5. For keyed writes: every attempt carries the same key.

Use `httpx.MockTransport` or `respx` in Python and a stub `HttpMessageHandler` in .NET. No real network, no sleeps.
