# Overload, queues, breakers and the outbox

Last verified: 2026-11-29.

## Contents
- Why overload is metastable
- Load shedding
- Bounded queues and backlog
- Circuit breakers and bulkheads
- Events and commands
- At-least-once delivery and the transactional outbox
- Checklist for a new queue or consumer

## Why overload is metastable

A metastable failure persists after its trigger is gone. The usual loop: a dependency slows, callers time out
and retry, the added load keeps the dependency slow, queues fill with work whose callers have already left, and
the service burns its capacity on that dead work. Removing the trigger (the slow deploy, the traffic spike) does
not end the outage; only removing the sustaining load does. Bronson et al. describe this as a system that has a
stable "good" state and a stable "bad" state, with retries and queues as the feedback that holds it in the bad
one.

The defences all cut that feedback: bounded retries with budgets (REL-2), deadlines so dead work is dropped
(REL-1), bounded queues and early rejection (REL-3), and breakers that stop calling a dependency that is failing
(REL-10).

## Load shedding

- Reject at the edge of the service, before doing expensive work: parse, authenticate cheaply, check the
  concurrency limit, then commit resources.
- Return 503 with `Retry-After` (server overloaded) or 429 (this client is over its quota). Clients and the
  retry policy treat both as retryable with backoff.
- Limit concurrency, not request rate, for protecting the service itself: concurrency tracks real resource use
  when latency changes. Rate limits belong to per-client quotas (SEC-8).
- Prioritise: health checks and control traffic ahead of user traffic, and interactive ahead of batch. Shed the
  lowest priority first.
- Measure goodput (successful responses within the deadline), not throughput. A service at 100% CPU returning
  timeouts has high throughput and zero goodput.

Python (ASGI) sketch:
```python
class ConcurrencyLimit:
    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app, self._slots = app, asyncio.Semaphore(limit)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self._slots.locked():  # no await between this check and acquire, so no race on one loop
            reject = JSONResponse({"type": "overloaded"}, status_code=503, headers={"Retry-After": "2"})
            await reject(scope, receive, send)
            return
        async with self._slots:
            await self.app(scope, receive, send)
```
Exempt the health endpoints from the limit, or a saturated instance fails liveness and is restarted.
.NET: `AddRateLimiter` with a concurrency limiter, `QueueLimit = 0` (or small), `RejectionStatusCode = 503`.

## Bounded queues and backlog

- Every in-memory queue has `maxsize`; every channel is `CreateBounded`. Choose the behaviour at the limit
  explicitly: reject (`put_nowait` → 503), block with a timeout (backpressure to the producer), or drop oldest
  (`BoundedChannelFullMode.DropOldest`, for telemetry and other lossy data).
- Size from Little's law: items in system = arrival rate × time in system. If a consumer handles 200 items/s
  and work is useless after 5 s, a queue longer than about 1,000 holds only dead work.
- For durable queues, set a message TTL and a dead-letter queue with a delivery-count limit. A poison message
  that is retried forever blocks its partition.
- Alarm on the age of the oldest message, not just depth. Depth depends on throughput; age is what the user feels.
- Under backlog, prefer newest-first or dropping stale work for interactive workloads; FIFO serves the requests
  whose callers gave up first. The Builders' Library describes using LIFO and per-customer fairness to recover.
- Separate queues for separate tenants or priorities (shuffle sharding at scale) so one noisy producer cannot
  fill the shared queue.

## Circuit breakers and bulkheads

- A breaker opens when the failure ratio over a window crosses a threshold, fails calls immediately while open,
  and lets a probe through after the break duration.
- Breakers are per dependency (per named client in .NET), never global.
- Breaker state is local to each client instance, so each sees only its own traffic. With many small clients
  the ratio is noisy and breakers flap; Brooker's simulations show early tripping. Prefer retry budgets and
  timeouts first; add a breaker where you have measured requests stacking up behind a dead dependency.
- A breaker that opens must produce a typed, fast error (`DependencyUnavailable`) and a metric; it is not a
  fallback trigger by default (REL-4).
- Bulkheads: separate connection pools, semaphores and worker pools per dependency or tenant. In Python, one
  `httpx.AsyncClient` per dependency with its own `Limits`, and one `Semaphore` per expensive downstream. In
  .NET, one typed client per dependency; separate `Channel<T>` consumers per workload.

## Events and commands
Keep the two message kinds distinct, because they fail differently:
- An **event** says something happened (`order.paid`). The publisher doesn't know or care who listens;
  zero consumers is fine; consumers must tolerate duplicates and reordering.
- A **command** (or intent, or job) asks for something to be done and needs an outcome: an
  acknowledgement window, retries with a cap, a dead-letter queue someone watches, and a way for the
  sender to learn it failed.

A command disguised as an event ("`invoice.needs_sending`", published and forgotten) loses work silently
when its one consumer is down or misconfigured. Services share data through these messages or an API,
never by reading each other's tables (DES-8).

## At-least-once delivery and the transactional outbox

Brokers redeliver on consumer crash, ack timeout and rebalance. Exactly-once delivery across a network is not on
offer; exactly-once *effect* is achieved by idempotent consumers.

**Producer side: the outbox.**
1. In the same database transaction as the state change, insert a row into `outbox(id, key, topic, payload,
   headers, created_at, attempts, last_error, published_at NULL)`. `key` is the aggregate id; `headers` carries
   the message id and trace context (OBS-2).
2. A relay publishes unpublished rows in three steps, none of which holds a transaction across the network:
   read a batch (`WHERE published_at IS NULL ORDER BY id LIMIT n`) and commit; publish in that order and wait for
   the broker's acks; mark the batch with `published_at = now()` in a second short transaction (DATA-6). CDC
   (Debezium on the WAL) is the alternative relay when you already run it.
3. The relay can publish a row twice (crash after publish, before the mark). That is fine because consumers are
   idempotent.
4. Ordering: run one active relay per partition of keys, and use the key as the broker partition key. A
   session-level `pg_try_advisory_lock(<partition>)` decides which relay process is active; the others wait
   to take over. Several relays sharing rows through `FOR UPDATE SKIP LOCKED` break per-key order: relay B
   publishes row 11 for a key while relay A still holds row 1. Use `SKIP LOCKED` only when consumers don't need
   order. A failover between relays can still reorder or repeat a few messages, so consumers that need
   per-entity order also carry a per-entity version and ignore anything older than what they have applied.
   Global order is not available; don't design for it.
5. A row that keeps failing blocks its partition, because skipping it would reorder its key. Count `attempts`,
   keep `last_error`, back off, and alert on the age of the oldest unpublished row. After a set number of
   attempts, move it to a parked table and alert; that breaks order for that key, which is the choice you make
   explicitly.
6. Purge published rows after a retention period (REL-11).

The schema, index and migration for the outbox table belong to `evolving-schemas`.

**Consumer side: idempotency.**
- Record the message id (or a business key) in a `processed_messages` table with a unique constraint, in the
  same transaction as the effect. On conflict, ack and skip.
- Or make the effect naturally idempotent: upsert to a final state, set rather than increment, include a version
  and ignore older versions.
- Ack only after the transaction commits. Acking first loses messages on crash.
- Side effects outside the database (emails, third-party calls) need their own idempotency key derived from the
  message (REL-9).

## Checklist for a new queue or consumer
- [ ] Bounded (in memory) or TTL plus dead-letter (durable), with a stated behaviour at the limit.
- [ ] Oldest-message-age metric and alarm.
- [ ] Consumer idempotent, with a duplicate-delivery test.
- [ ] Producer uses the outbox if the publish accompanies a database change.
- [ ] Trace context injected into message headers (OBS-2).
- [ ] Consumer concurrency bounded; per-message deadline.
- [ ] Shutdown stops pulling, finishes the current message, then exits (REL-13).
- [ ] Retention on processed-message and outbox tables.

Sources: Bronson et al., "Metastable Failures in Distributed Systems",
https://sigops.org/s/conferences/hotos/2021/papers/hotos21-s11-bronson.pdf ; Builders' Library, "Using load
shedding to avoid overload", https://aws.amazon.com/builders-library/using-load-shedding-to-avoid-overload/ ;
"Avoiding insurmountable queue backlogs", https://aws.amazon.com/builders-library/avoiding-insurmountable-queue-backlogs/ ;
Hébert, "Queues Don't Fix Overload", https://ferd.ca/queues-don-t-fix-overload.html ; Brooker, "Fixing retries
with token buckets and circuit breakers", https://brooker.co.za/blog/2022/02/28/retries.html ; Richardson,
"Transactional outbox", https://microservices.io/patterns/data/transactional-outbox.html
