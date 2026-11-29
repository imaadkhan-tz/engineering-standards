# Reliability rules: full entries

Last verified: 2026-11-29. Assumes Python 3.12+, httpx 0.28+, stamina 26.x, .NET 10 with
Microsoft.Extensions.Http.Resilience.

## Contents
- REL-1 Timeouts from budgets, deadlines propagate
- REL-2 Retry only transient failures of safe calls, once in the stack
- REL-3 Bound everything; shed load early
- REL-4 Avoid fallbacks you don't exercise
- REL-5 Shallow liveness, local readiness
- REL-6 Two-phase, rollback-safe changes
- REL-7 SLOs and burn-rate paging
- REL-8 Idempotent consumers and a transactional outbox
- REL-9 Idempotency keys on retried side effects
- REL-10 Circuit breakers and bulkheads
- REL-11 Steady state: purge what accumulates
- REL-12 Static stability
- REL-13 Graceful shutdown
- REL-14 Feature flags with owners and expiry
- REL-15 Blameless postmortems
- REL-16 Configure the resilience library deliberately

---

### REL-1 · MUST · Give every remote call explicit connect and total timeouts from a budget, and propagate the deadline
**Why:** A call with no timeout holds a worker, a connection and a caller until something else gives up.
When the dependency slows down, every worker ends up waiting on it and the service stops answering
anything, including requests that never touch that dependency. Library defaults do not save you:
`requests` has no timeout at all, .NET `HttpClient.Timeout` is 100 seconds, aiohttp's total timeout is
300 seconds. A timeout longer than the caller's own deadline is wasted work, because the caller has
already gone.

**Bad / good:**
```python
# Bad: no timeout; a slow dependency pins this worker indefinitely.
resp = requests.post(f"{BASE}/v1/quotes", json=payload)

# Good: one client per process with explicit phase timeouts, bounded by the caller's remaining budget.
QUOTES_TIMEOUT = httpx.Timeout(connect=0.5, read=2.0, write=2.0, pool=0.5)

async def get_quote(client: httpx.AsyncClient, payload: QuoteRequest, deadline: Deadline) -> Quote:
    async with asyncio.timeout(deadline.remaining(cap=2.5)):   # total, including retries
        resp = await client.post("/v1/quotes", json=payload.model_dump(), timeout=QUOTES_TIMEOUT)
    resp.raise_for_status()
    return Quote.model_validate_json(resp.content)
```
```csharp
// Good: per-client attempt and total timeouts; the request token carries the caller's deadline.
builder.Services.AddHttpClient<QuotesClient>(c => c.BaseAddress = new("https://quotes.internal"))
    .AddStandardResilienceHandler(o =>
    {
        o.AttemptTimeout.Timeout = TimeSpan.FromSeconds(2);
        o.TotalRequestTimeout.Timeout = TimeSpan.FromSeconds(5);
    });
// In the handler: await _quotes.GetAsync(request, httpContext.RequestAborted);
```
Pick the per-attempt timeout from the dependency's measured latency at an acceptable false-timeout rate
(for example p99.9 if 0.1% spurious timeouts is acceptable), then check it fits inside the caller's
budget. See [timeouts-and-retries.md](timeouts-and-retries.md) for deadline propagation.

**Enforced by:** ruff `S113` (requests and httpx calls without `timeout`); review for budgets and `.NET`
client configuration.

**Doesn't apply when:** the call is a long-lived stream or subscription (SSE, gRPC streaming, a queue
consumer's long poll). Those need an idle or heartbeat timeout instead of a total one.

**Source:** AWS Builders' Library, "Timeouts, retries, and backoff with jitter",
https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/ ; Nygard, *Release It!*
2nd ed., "Timeouts" stability pattern; requests docs on timeouts,
https://requests.readthedocs.io/en/latest/user/advanced/#timeouts

---

### REL-2 · MUST · Retry only transient failures of idempotent or keyed calls, at one layer, with capped attempts, jittered backoff and a retry budget
**Why:** Retries are a load multiplier. AWS describes a five-deep call stack where every layer tries each call
three times: the database at the bottom sees 243x the load (3^5; the article says "three retries", but its
arithmetic counts three attempts, and three retries after the first try would be 4^5 = 1,024x). Retrying without jitter synchronises clients
into waves that hit the recovering dependency together. Retrying a 400 or a bug repeats the failure, and
retrying a non-idempotent write can apply it twice.

The policy, all parts required:
- **What:** connection errors, timeouts on idempotent calls, 408, 429 (honour `Retry-After`), 502, 503, 504.
  Never other 4xx, never validation errors, never unknown exceptions (those are bugs, see ERR-4).
- **Where:** one layer, usually the client closest to the dependency. Everything above it fails fast.
- **How many:** at most 3 attempts in total per request.
- **How:** exponential backoff with jitter. Brooker's comparison found equal jitter worst; full jitter and
  decorrelated jitter are close, full doing less work and decorrelated finishing slightly sooner. Default
  to full jitter: `sleep = random.uniform(0, min(cap, base * 2 ** attempt))`.
- **How much in total:** a retry budget so retries stay under about 10% of requests from a client; when the
  budget is spent, fail instead of retrying.
- **Within what time:** the total of all attempts and sleeps fits the REL-1 deadline.

**Bad / good:**
```python
# Bad: retries everything (including 400s and bugs), forever-ish, in lockstep, on a POST with no key.
for _ in range(5):
    try:
        return requests.post(url, json=body).json()
    except Exception:
        time.sleep(1)

# Good: stamina (wraps tenacity with safe defaults); predicate limits retries to transient failures.
def _transient(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {408, 429, 502, 503, 504}
    return isinstance(exc, httpx.TransportError)

@stamina.retry(on=_transient, attempts=3, timeout=4.0)
async def fetch_rates(client: httpx.AsyncClient, base: str) -> Rates:
    resp = await client.get("/v1/rates", params={"base": base}, timeout=RATES_TIMEOUT)
    resp.raise_for_status()
    return Rates.model_validate_json(resp.content)
```
```csharp
// Good: the standard handler retries 408/429/5xx and transport errors with exponential backoff and jitter.
// Cap attempts and keep it the only retry layer; do not wrap this client call in another retry.
.AddStandardResilienceHandler(o =>
{
    o.Retry.MaxRetryAttempts = 2;              // 3 attempts in total
    o.Retry.DisableForUnsafeHttpMethods();     // POST/PATCH/PUT/DELETE: see REL-9 for keyed writes
});
```
**Enforced by:** review; `silent-failure-hunter` agent flags unbounded and blind retry loops.

**Doesn't apply when:** a durable queue owns the retry (the message is redelivered with backoff and a
dead-letter limit). Then the consumer does not also retry in-process, beyond perhaps one fast attempt.

**Source:** Builders' Library (243x, retry at one layer, token-bucket limiting),
https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/ ; Brooker, "Exponential
Backoff and Jitter", https://aws.amazon.com/blogs/architecture/exponential-backoff-and-jitter/ ; Google SRE
book, "Handling Overload" (per-request budget of up to three attempts; per-client retries kept below 10%),
https://sre.google/sre-book/handling-overload/

---

### REL-3 · MUST · Bound every queue, pool and in-flight count, and shed excess load early
**Why:** A service that accepts more work than it can finish does not get slower in proportion. Queued
requests age past their callers' timeouts, so the service spends its capacity on work nobody is waiting
for, goodput falls toward zero, and the backlog keeps the system down after the trigger is gone (a
metastable failure). Queues delay overload; they do not fix it. Rejecting early is cheap and gives the
caller a clear signal.

**Bad / good:**
```python
# Bad: unbounded buffer; under a burst, memory grows and every item is stale by the time it runs.
jobs: asyncio.Queue[Job] = asyncio.Queue()

# Good: bounded, with an explicit decision at the limit.
jobs: asyncio.Queue[Job] = asyncio.Queue(maxsize=1_000)

async def submit(job: Job) -> None:
    try:
        jobs.put_nowait(job)
    except asyncio.QueueFull:
        metrics.jobs_rejected.add(1)
        raise ServiceOverloaded(retry_after_s=5) from None   # boundary maps to 503 + Retry-After
```
```csharp
// Good: a bounded channel and the built-in concurrency limiter in front of the endpoint.
var channel = Channel.CreateBounded<Job>(new BoundedChannelOptions(1_000)
{
    FullMode = BoundedChannelFullMode.Wait   // producers await; pair with a timeout token
});
builder.Services.AddRateLimiter(o => o.AddConcurrencyLimiter("quotes", l => { l.PermitLimit = 64; l.QueueLimit = 0; }));
```
Under backlog, also drop work whose caller has already timed out (check the deadline before starting),
and alarm on the age of the oldest item, not just queue depth.

**Enforced by:** review; `data-reviewer` agent for unbounded queries.

**Doesn't apply when:** the queue is a durable log whose consumers are allowed to lag (analytics, audit),
the producer is not waiting on the result, and you alarm on lag. It still needs retention (REL-11).

**Source:** Builders' Library, "Using load shedding to avoid overload",
https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/ and "Avoiding insurmountable
queue backlogs", https://aws.amazon.com/builders-library/avoiding-insurmountable-queue-backlogs/ ; Hébert,
"Queues Don't Fix Overload", https://ferd.ca/queues-don-t-fix-overload.html ; Bronson et al., "Metastable
Failures in Distributed Systems" (HotOS 2021),
https://sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf

---

### REL-4 · SHOULD · Remove fallbacks you do not exercise continuously; prefer failing fast
**Why:** A fallback path runs only during an incident, so it is untested, often depends on the same thing
that failed, and can put new load on a system already in trouble. It also hides that the primary path is
broken. The Builders' Library position is to make the primary path more reliable, or to make the fallback
the path you run all the time.

**Bad / good:**
```python
# Bad: silent fallback to a different code path that has never run in production.
try:
    price = await pricing.quote(sku)
except Exception:
    price = legacy_pricing_db.lookup(sku)      # stale, different rules, untested

# Good: fail fast with a typed error; the caller decides (and the error is counted).
price = await pricing.quote(sku)               # raises DependencyUnavailable -> 503
```
If a degraded mode is a product decision (show recommendations from yesterday), make it the steady-state
path (precompute and push, read locally) and count every use. See ERR-9.

**Enforced by:** `silent-failure-hunter` agent; a test that forces the fallback.

**Doesn't apply when:** the fallback is static, local and exercised on every request (serving a precomputed
snapshot that the system refreshes in the background). That is static stability (REL-12), not fallback.

**Source:** Builders' Library, "Avoiding fallback in distributed systems",
https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/

---

### REL-5 · MUST · Keep liveness shallow; readiness reports only whether this instance can serve
**Why:** A liveness probe that checks the database restarts every pod when the database blips, turning a
dependency incident into a fleet-wide restart storm with cold caches. A readiness probe that fails when a
shared dependency fails removes every instance from the load balancer at once, so even requests that
didn't need the dependency fail.

**Bad / good:**
```python
# Bad: both probes depend on Postgres.
@app.get("/healthz")
async def health() -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ok"}

# Good: liveness proves the process can respond; readiness reflects local state only.
@app.get("/livez")
async def livez() -> Response:
    return Response(status_code=200)

@app.get("/readyz")
async def readyz(request: Request) -> Response:
    s = request.app.state
    ready = s.started and not s.draining and s.pool_initialised
    return Response(status_code=200 if ready else 503)
```
```csharp
builder.Services.AddHealthChecks()
    .AddCheck("self", () => HealthCheckResult.Healthy(), tags: ["live"])
    .AddCheck<WarmupCheck>("warmup", tags: ["ready"]);
app.MapHealthChecks("/livez", new() { Predicate = r => r.Tags.Contains("live") });
app.MapHealthChecks("/readyz", new() { Predicate = r => r.Tags.Contains("ready") });
```
Report dependency health as metrics and alerts, not as probe failures.

**Enforced by:** review.

**Doesn't apply when:** the dependency is local to the instance (a sidecar, a local disk, a per-instance
cache warm-up). Failing readiness on those is correct.

**Source:** Builders' Library, "Implementing health checks",
https://aws.amazon.com/builders-library/implementing-health-checks/ ; Kubernetes, "Configure Liveness,
Readiness and Startup Probes",
https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/

---

### REL-6 · MUST · Ship changes to shared formats in two phases, reader first, so every deploy can roll back
**Why:** During a rolling deploy old and new versions run side by side, and after a rollback the old
version reads whatever the new one wrote. If the new version writes a message field, cache entry, enum
value or column the old version cannot read, the rollback fails or corrupts data.

**Bad / good:**
```text
Bad:  one deploy starts writing OrderPlaced v2 (amount -> amount_minor) and reads only v2.
Good: deploy 1 reads v1 and v2, still writes v1. Verify, and confirm deploy 1 can be rolled back.
      deploy 2 writes v2. Rolling back to deploy 1 is safe because it reads v2.
      deploy 3 (later) stops reading v1.
```
The same applies to database schemas (expand/contract, DATA-1), configuration keys, and serialised cache
values (include a version in the key or payload).

**Enforced by:** review; a rollback test in staging for format changes.

**Doesn't apply when:** the data never leaves the process and is never persisted.

**Source:** Builders' Library, "Ensuring rollback safety during deployments",
https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/

---

### REL-7 · SHOULD · Define SLOs at the user boundary and page on multiwindow burn rate, with a runbook for every page
**Why:** Paging on CPU, memory or a single error spike wakes people for things users never felt and misses
slow burns that users did feel. Burn-rate alerts page in proportion to how fast the error budget is being
spent, and the short confirmation window makes them reset quickly once the problem stops. A page without a
runbook makes the responder rediscover the system at 3 a.m.

**Bad / good:**
```yaml
# Bad: cause-based page.
- alert: HighCPU
  expr: avg(rate(process_cpu_seconds_total[5m])) > 0.8

# Good: 99.9% SLO, fast-burn page (14.4x over 1h, confirmed over 5m). Full table in slos-and-alerting.md.
- alert: CheckoutAvailabilityFastBurn
  expr: |
    (sum(rate(http_server_request_duration_seconds_count{route="/checkout",status=~"5.."}[1h]))
      / sum(rate(http_server_request_duration_seconds_count{route="/checkout"}[1h]))) > (14.4 * 0.001)
    and
    (sum(rate(http_server_request_duration_seconds_count{route="/checkout",status=~"5.."}[5m]))
      / sum(rate(http_server_request_duration_seconds_count{route="/checkout"}[5m]))) > (14.4 * 0.001)
  annotations:
    runbook_url: https://runbooks.example.internal/checkout-availability
```
**Enforced by:** review; alert rules linted for a `runbook_url` annotation.

**Doesn't apply when:** a batch or internal tool with no users waiting. It still needs a freshness or
completion alert.

**Source:** Google SRE Workbook, "Alerting on SLOs" (table for a 99.9% SLO),
https://sre.google/workbook/alerting-on-slos/ ; SRE book, "Service Level Objectives",
https://sre.google/sre-book/service-level-objectives/

---

### REL-8 · MUST · Make consumers idempotent and publish events through a transactional outbox
**Why:** Every real message broker delivers at least once, so every consumer sees duplicates. Writing to
the database and then publishing (or the reverse) is a dual write: a crash between the two loses the event
or publishes one for a change that rolled back.

**Bad / good:**
```python
# Bad: dual write. A crash after commit loses the event; a publish failure after commit leaves state inconsistent.
async with session.begin():
    session.add(order)
await broker.publish("order.placed", order_event(order))

# Good: the event row commits atomically with the change; a relay publishes and marks it sent.
async with session.begin():
    session.add(order)
    session.add(OutboxMessage(topic="order.placed", key=str(order.id), payload=order_event(order)))

# Consumer: record the message id in the same transaction as the effect; a duplicate hits the unique key.
# (insert is sqlalchemy.dialects.postgresql.insert)
async def handle(msg: Message) -> None:
    async with session.begin():
        inserted = await session.execute(
            insert(ProcessedMessage).values(id=msg.id).on_conflict_do_nothing().returning(ProcessedMessage.id)
        )
        if inserted.scalar_one_or_none() is None:
            return                                     # already processed
        await apply_effect(session, msg)
```
See [overload-and-queues.md](overload-and-queues.md) for the relay, ordering and retention, and
`evolving-schemas` for transaction scope (DATA-6).

**Enforced by:** review; a test that delivers the same message twice and asserts one effect.

**Doesn't apply when:** the effect is naturally idempotent (an upsert to the same final state, a `SET`
rather than an increment) and you can show it.

**Source:** Kleppmann, *Designing Data-Intensive Applications*, ch. 11; Richardson, "Pattern: Transactional
outbox", https://microservices.io/patterns/data/transactional-outbox.html

---

### REL-9 · MUST · Send an idempotency key, reused across every attempt, on any retried call with side effects
**Why:** A timeout does not mean the request failed. It means you don't know. If the first attempt reached
the provider and only the response was lost, a retry without a key creates a second charge, a second email,
a second shipment. The key has to be derived from the logical operation and created before the first
attempt; a key generated inside the retry loop is a new key per attempt and protects nothing.

**Bad / good:**
```python
# Bad: new key on every attempt.
@stamina.retry(on=_transient, attempts=3)
async def charge(order: Order) -> Charge:
    return await payments.create_charge(order.total, idempotency_key=str(uuid4()))

# Good: the key belongs to a payment attempt row committed before the first call, so it is stable across
# retries, restarts and redeliveries, and a new card after a decline is a new attempt with a new key.
@stamina.retry(on=_transient, attempts=3, timeout=8.0)
async def charge(attempt: PaymentAttempt) -> Charge:
    return await payments.create_charge(attempt.amount, attempt.payment_method_id,
                                        idempotency_key=f"payment-attempt-{attempt.id}")
```
Keying on the order instead (`f"order-{order.id}-charge"`) breaks the second legitimate attempt: after a
decline, the customer's retry with another card reuses the key, and the provider replays the decline or
rejects the changed parameters. Know the provider's key semantics: Stripe, for example, may prune keys once
they are at least 24 hours old, and a reused key with different parameters is an error, not a replay. If the provider supports no
keys, do not retry the write automatically; reconcile instead (query by your reference, then decide).

**Enforced by:** review; a test that retries after a simulated lost response and asserts one effect.

**Doesn't apply when:** the call is safe or idempotent by its contract (GET, a PUT of a full resource,
a DELETE by id).

**Source:** Builders' Library, "Making retries safe with idempotent APIs",
https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/ ; Stripe, "Idempotent
requests", https://docs.stripe.com/api/idempotent_requests

---

### REL-10 · SHOULD · Put a circuit breaker and a separate resource pool on each critical dependency
**Why:** Without a breaker, every request keeps paying the full timeout against a dependency that is down,
which holds workers and connections. Without a bulkhead, one slow dependency exhausts the shared pool
(threads, connections, semaphore slots) and takes down unrelated endpoints.

**Bad / good:**
```python
# Bad: one global semaphore and one connection pool shared by every dependency.
# Good: per-dependency limits so a slow search service cannot starve checkout.
search_limit = asyncio.Semaphore(20)
payments_client = httpx.AsyncClient(base_url=PAYMENTS, limits=httpx.Limits(max_connections=50))
search_client = httpx.AsyncClient(base_url=SEARCH, limits=httpx.Limits(max_connections=20))
```
In .NET the standard handler includes a circuit breaker per named client (defaults: 10% failure ratio,
minimum throughput 100, 30 s sampling, 5 s break). Use a separate named or typed client per dependency so
breakers and connection pools are separate. Python has no standard breaker; prefer a retry budget and
tight timeouts first, and add a breaker (for example `aiobreaker` or a small in-house one) only when
measurements show requests piling up behind a dead dependency.

Brooker's simulations show client-side breakers can trip at around half the failure rate you expect and
can make partial outages worse, because each client sees only its own slice of traffic. Tune them on
traffic you have measured.

**Enforced by:** review.

**Doesn't apply when:** a single dependency with no other work in the process (a worker that only calls one
API). The bulkhead is then the process itself.

**Source:** Nygard, *Release It!* 2nd ed., "Circuit Breaker" and "Bulkheads"; Brooker, "Fixing retries with
token buckets and circuit breakers", https://brooker.co.za/blog/2022/02/28/retries.html ; Microsoft,
"Build resilient HTTP apps", https://learn.microsoft.com/dotnet/core/resilience/http-resilience

---

### REL-11 · SHOULD · Give everything that accumulates a purge mechanism
**Why:** Tables of sessions, outbox rows, idempotency keys, audit logs, temp files, uploaded blobs and cache
keys grow until a disk fills or a query that used to take 5 ms takes 5 s. "Steady state" means the system
can run indefinitely without a human cleaning up.

**Bad / good:**
```python
# Bad: processed_messages grows forever.
# Good: retention stated next to the table and enforced by a scheduled, batched purge.
PROCESSED_MESSAGE_RETENTION = timedelta(days=14)   # must exceed the broker's max redelivery window

async def purge_processed(session: AsyncSession, now: datetime) -> int:
    result = await session.execute(
        delete(ProcessedMessage)
        .where(ProcessedMessage.id.in_(
            select(ProcessedMessage.id)
            .where(ProcessedMessage.processed_at < now - PROCESSED_MESSAGE_RETENTION)
            .limit(5_000)
        ))
    )
    return result.rowcount
```
**Enforced by:** review: every new table, bucket, directory or key prefix states its retention.

**Doesn't apply when:** the data is a legal record that must be kept. State that retention explicitly instead.

**Source:** Nygard, *Release It!* 2nd ed., "Steady State" stability pattern.

---

### REL-12 · SHOULD · Keep the request path statically stable
**Why:** If serving a request requires calling the control plane (a config service, a service registry, an
auth metadata endpoint, a feature-flag API), an outage there becomes an outage everywhere. A statically
stable system keeps serving with the last known good state when those are impaired.

**Bad / good:**
```python
# Bad: every request fetches flags and config remotely.
flags = await flag_service.get_all(tenant_id)

# Good: a background refresher keeps a local snapshot; requests read memory. Staleness is measured.
flags = flag_snapshot.current()          # refreshed every 30 s; age exported as a metric, alert if > 10 min
```
**Enforced by:** review.

**Doesn't apply when:** the call is itself the data plane (the request is "change the config").

**Source:** Builders' Library, "Static stability using Availability Zones",
https://aws.amazon.com/builders-library/static-stability-using-availability-zones/

---

### REL-13 · MUST · Handle SIGTERM: fail readiness, stop intake, drain in-flight work, then exit
**Why:** Orchestrators send SIGTERM, wait a grace period (30 s by default in Kubernetes), then SIGKILL. A
process that exits immediately drops in-flight requests and half-processed messages on every deploy. A
process that ignores SIGTERM is killed mid-write at the deadline. Endpoint removal is asynchronous, so new
requests can arrive for a few seconds after SIGTERM.

**Bad / good:**
```python
# Bad: uvicorn runs lifespan shutdown only after its HTTP drain, so this 503 is never served and the consumer
# keeps pulling during the drain. 20 s + 20 s plus preStop overruns a 30 s grace period.
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    consumer = asyncio.create_task(run_consumer(stop_event))
    try:
        yield
    finally:
        state.draining = True
        stop_event.set()
        async with asyncio.timeout(20):
            await consumer                            # a TimeoutError here also skips aclose()
        await app.state.http.aclose()
# uvicorn app:app --timeout-graceful-shutdown 20
```
<!-- snippet: rel-13-shutdown -->
```python
# Good (FastAPI on uvicorn, Kubernetes). Budget inside terminationGracePeriodSeconds = 30:
# preStop 5 s + HTTP drain 10 s (uvicorn --timeout-graceful-shutdown 10) + consumer drain 10 s + 5 s margin.
PRESTOP_S, CONSUMER_DRAIN_S = 5, 10

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    app.state.draining = False
    app.state.stop = asyncio.Event()
    app.state.http = httpx.AsyncClient(timeout=DEFAULT_TIMEOUT)
    consumer = asyncio.create_task(run_consumer(app.state.stop))
    try:
        yield
    finally:                                          # runs after uvicorn has drained HTTP
        app.state.stop.set()                          # normally already set by the preStop hook
        try:
            async with asyncio.timeout(CONSUMER_DRAIN_S):
                await consumer                        # on timeout the consumer task is cancelled too
        except TimeoutError:
            log.warning("consumer drain timed out; its message will be redelivered")
        finally:
            await app.state.http.aclose()

app = FastAPI(lifespan=lifespan)

@app.get("/internal/prestop", include_in_schema=False)   # the pod's preStop httpGet hook; not routed publicly
async def prestop(request: Request) -> Response:
    request.app.state.draining = True                 # /readyz answers 503 from now on
    request.app.state.stop.set()                      # the consumer stops pulling, finishes its message
    await asyncio.sleep(PRESTOP_S)                    # load balancers stop routing before SIGTERM arrives
    return Response(status_code=204)
```
```csharp
builder.Services.Configure<HostOptions>(o => o.ShutdownTimeout = TimeSpan.FromSeconds(20)); // default 30 s
// BackgroundService: honour stoppingToken, finish the current item, do not start a new one.
```
Readiness has to flip at the start of termination, in the preStop hook, because once SIGTERM arrives uvicorn
closes its listener and runs lifespan shutdown only after the drain. Keep preStop, the HTTP drain and the
consumer drain together under `terminationGracePeriodSeconds`. Details in
[health-and-rollouts.md](health-and-rollouts.md).

**Enforced by:** review; a test or local run that sends SIGTERM mid-request.

**Doesn't apply when:** a one-shot job whose work is idempotent and restartable; it may exit on SIGTERM.

**Source:** Kubernetes, "Pod Lifecycle: Termination of Pods",
https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination ; Twelve-Factor,
"Disposability", https://12factor.net/disposability ; `HostOptions.ShutdownTimeout`,
https://learn.microsoft.com/dotnet/api/microsoft.extensions.hosting.hostoptions.shutdowntimeout

---

### REL-14 · SHOULD · Give every feature flag an owner, a safe default, and a removal date
**Why:** Flags are branches in production that multiply the states nobody tested. Old flags get
repurposed: Knight Capital lost about $460 million in 45 minutes in 2012 after a deploy reused a flag that
reactivated dead code on a server that had not received the new build. A flag whose fetch fails needs a
default that is safe, which for a new feature is "off".

**Bad / good:**
```python
# Bad: anonymous flag, default unclear, lives forever.
if flags.is_on("new_pricing"):
    ...

# Good: declared once, with an owner, a default and an expiry that CI checks.
NEW_PRICING = Flag(key="pricing.v2_engine", owner="team-pricing", default=False, expires=date(2027, 2, 1))
if flags.enabled(NEW_PRICING, tenant_id=tenant_id):
    ...
```
Remove the flag and the dead branch in the same change once it is fully on. Never reuse a flag key.

**Enforced by:** review; a CI check that fails on expired flag declarations.

**Doesn't apply when:** permanent operational switches (kill switches, load-shedding toggles). Mark them
permanent, with an owner.

**Source:** Hodgson, "Feature Toggles (aka Feature Flags)", https://martinfowler.com/articles/feature-toggles.html ;
SEC press release on Knight Capital (2013), https://www.sec.gov/newsroom/press-releases/2013-222

---

### REL-15 · SHOULD · Follow user-visible incidents with a blameless postmortem whose action items have owners and dates
**Why:** Postmortems that name a person teach everyone to hide mistakes, and the system keeps the same
traps. Postmortems without tracked action items produce a document and no change.

**Bad / good:**
```text
Bad:  "Root cause: engineer ran the migration in the wrong environment."
Good: "Contributing factors: prod and staging credentials were interchangeable in the CLI; the migration
       tool had no environment confirmation; the alert fired 40 minutes after impact began.
       Actions: separate credentials (owner, date); confirmation prompt (owner, date); burn-rate alert (owner, date)."
```
Template in [slos-and-alerting.md](slos-and-alerting.md).

**Enforced by:** review.

**Doesn't apply when:** an incident below the team's agreed threshold (no user impact, no budget burn).

**Source:** Google SRE book, "Postmortem Culture: Learning from Failure",
https://sre.google/sre-book/postmortem-culture/

---

### REL-16 · SHOULD · Use the platform resilience library and configure it deliberately
**Why:** Hand-rolled retry loops are where the bugs in REL-2 live: no jitter, retrying everything, keys
regenerated per attempt. The libraries get the mechanics right, but their defaults are not your policy.
The .NET standard resilience handler retries all HTTP methods by default, POST included, which duplicates
writes; stamina defaults to 10 attempts and a 45 s total, more than most request paths can afford.

**Bad / good:**
```python
# Bad: tenacity with no stop, no jitter and a catch-all.
@tenacity.retry(wait=tenacity.wait_fixed(1))
async def call() -> None: ...

# Good: stamina as the default. `on` is required, backoff is exponential with jitter. Tighten the limits.
@stamina.retry(on=_transient, attempts=3, timeout=4.0)
async def call() -> None: ...
```
```csharp
// Good: standard pipeline (rate limiter, total timeout, retry, circuit breaker, attempt timeout),
// with retries off for unsafe methods unless the request carries an idempotency key.
services.AddHttpClient<PaymentsClient>()
    .AddStandardResilienceHandler(o => o.Retry.DisableForUnsafeHttpMethods());
```
Default for Python: **stamina**. It wraps tenacity, requires you to name what to retry, applies
exponential backoff with jitter, caps attempts and total time, and has a testing mode
(`stamina.set_testing(True)`) that removes waits in tests. Use tenacity directly only when you need
something stamina doesn't expose, such as waiting on a server's `Retry-After`. Never use Polly v7-style
hand-built policies in new .NET code.

**Enforced by:** review; BannedApiAnalyzers can ban direct Polly v7 APIs in .NET.

**Doesn't apply when:** the SDK has its own retry with sane limits (cloud SDKs usually do). Configure that
one, and don't add a second layer around it.

**Source:** Microsoft, "Build resilient HTTP apps: key development patterns" (standard handler defaults and
"retries for all HTTP methods" by default), https://learn.microsoft.com/dotnet/core/resilience/http-resilience ;
stamina docs, https://stamina.hynek.me/en/stable/api.html
