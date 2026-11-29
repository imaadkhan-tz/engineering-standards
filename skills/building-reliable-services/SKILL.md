---
name: building-reliable-services
description: Use when code calls another service, database or third-party API, adds retries, timeouts, queues, workers, health checks, feature flags or shutdown handling, changes how a service is deployed or rolled back, or defines SLOs and alerts. Also use when reviewing any of these.
---

# Building reliable services

Most outages are not caused by one component failing. They are caused by the rest of the system
reacting badly to it: callers that wait forever, retries that multiply load on a struggling dependency,
queues that hide overload until recovery takes hours, health checks that pull every instance out at once,
and deploys that cannot be rolled back. Reliability work is deciding, in advance and in code, what each
call does when the thing on the other end is slow, down or overloaded, and making sure the answer
reduces load instead of adding it.

## When to use
- Adding or changing any network call: HTTP, gRPC, database, cache, queue, LLM or payment provider.
- Writing retry logic, a resilience pipeline, a circuit breaker, a fallback, or a "safe default".
- Adding a queue, worker, scheduler, background job or consumer.
- Adding health endpoints, graceful shutdown, feature flags, or anything that changes rollout or rollback.
- Defining SLOs, alerts, runbooks, or writing up an incident.

## When not to use
- Error types, `try`/`except` shape and error responses: `handling-errors` (ERR-*) covers those.
- Async mechanics (event loop, TaskGroup, CancellationToken flow): `writing-concurrent-code`.
- Schema changes and backfills: `evolving-schemas`. Idempotency keys on endpoints you expose: `designing-apis` (API-3).

## Process
1. **Map the dependencies.** For the code you are touching, list every remote call and what the caller
   is waiting on. Done when each call has a named owner, a latency percentile (or "unknown, measure
   first"), and a statement of whether it is idempotent.
2. **Set the budget.** Start from the caller's deadline or the SLO and divide it across calls. Done when
   every call has an explicit connect and total timeout no larger than the remaining budget, and none
   relies on a library default (REL-1).
3. **Decide the retry policy in one place.** Done when each call is either not retried, or retried at a
   single layer with capped attempts, backoff with jitter, a retry budget, and either a naturally
   idempotent operation or an idempotency key reused across attempts (REL-2, REL-9).
4. **Bound everything that can grow.** Queues, worker pools, in-flight requests, result sets, payloads,
   caches, log and temp files. Done when each has a limit and a stated behaviour at the limit: reject
   with 429/503, drop the oldest, or block the producer with a timeout (REL-3, REL-11).
5. **Design the failure modes.** Decide what happens when each dependency is down. Done when the answer
   is "fail fast and report" or a fallback that is exercised continuously and visible in metrics (REL-4,
   REL-10), and authorization never degrades to "allow".
6. **Make it deployable.** Done when liveness is shallow, readiness reflects only this instance's ability
   to serve, SIGTERM drains in-flight work inside the grace period, and any change to a shared format
   (schema, message, cache entry, config) ships reader-first so the previous version can still run
   (REL-5, REL-6, REL-13).
7. **Make it operable.** Done when the user-facing behaviour has an SLI, alerts page on burn rate with a
   runbook link, new flags have an owner and removal date, and the change is visible on a deploy marker
   (REL-7, REL-14, OBS-9).
8. **Prove the failure paths.** Done when a test or a local fault injection shows each designed behaviour:
   the timeout fires, a non-retryable error is not retried, a duplicate message has no second effect,
   shutdown finishes in-flight work.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- REL-1: Give every remote call explicit connect and total timeouts derived from a budget, and propagate the deadline.
- REL-2: Retry only transient failures of idempotent or keyed calls, at one layer, with capped attempts, jittered backoff and a retry budget.
- REL-9: Send an idempotency key, reused across every attempt, on any retried call that has side effects.
- REL-8: Make consumers idempotent and publish events through a transactional outbox, never a dual write.
- REL-3: Bound every queue, pool and in-flight count, and shed excess load early with 429/503.
- REL-16: Use the platform resilience library and configure it deliberately; never trust its defaults for writes.
- REL-13: Handle SIGTERM: fail readiness, stop intake, drain in-flight work within the grace period, then exit.
- REL-5: Keep liveness shallow; readiness reports only whether this instance can serve.
- REL-6: Ship changes to shared formats in two phases, reader first, so every deploy can roll back.
- REL-4: Remove fallbacks you do not exercise continuously; prefer failing fast.
- REL-10: Put a circuit breaker and a separate resource pool (bulkhead) on each critical dependency.
- REL-12: Keep the request path statically stable: it must not need the control plane to serve.
- REL-11: Give everything that accumulates (rows, files, keys, logs, sessions) a purge mechanism.
- REL-7: Define SLOs at the user boundary and page on multiwindow burn rate, with a runbook for every page.
- REL-14: Give every feature flag an owner, a default that is safe, and a removal date.
- REL-15: Follow user-visible incidents with a blameless postmortem whose action items have owners and dates.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "The library has a sensible default timeout." | `requests` has none. .NET `HttpClient` waits 100 s. aiohttp waits 5 minutes. A default chosen by someone who has never seen your SLO is not a decision. |
| "Retrying makes it more reliable." | During an outage retries multiply load on the thing that is already failing. Three attempts at each of five layers is 243x the load. Retries help only for transient faults, at one layer, under a budget. |
| "It's a POST but it will almost never be retried." | It will be retried exactly when the network is flaky, and the first attempt may have succeeded. That is how customers get charged twice. Key it or don't retry it. |
| "The queue absorbs bursts." | An unbounded queue turns a burst into an outage: latency grows until every queued item has already timed out at the caller, and the backlog takes hours to drain. Bound it and reject. |
| "If the database is down, readiness should fail." | Then every instance fails at once and the load balancer has nothing to route to. Readiness reports this instance, not a shared dependency. |
| "We'll just roll back if it breaks." | Only if the previous version can read what the new version wrote. Without a reader-first phase, rollback is a second outage. |
| "Falling back to the cache is safer than erroring." | A fallback that runs once a year is the least-tested code you own, and it runs at the worst moment. Exercise it continuously or fail fast. |
| "Alert on high CPU so we catch it early." | CPU is a cause, not a symptom. Page on what users feel (SLO burn) and put causes on dashboards. |
| "The flag is temporary." | So was the one behind Knight Capital's $460M loss. Give it an owner and a date. |

## Red flags
- `requests.get(` / `requests.post(` / `httpx.Client()` / `new HttpClient(` without a timeout argument; `timeout=None`.
- A `while True:` or `for attempt in range(` around a call, with `time.sleep(` or `Task.Delay(` and no jitter.
- `except Exception:` inside a retry loop (retries bugs and 4xx).
- Retry on `POST`, `PATCH` or a message publish with no idempotency key; a key generated inside the retry loop.
- `AddStandardResilienceHandler()` on a client that sends writes, without `DisableForUnsafeHttpMethods()` or a keyed request.
- Retries configured both in the HTTP client and in the caller, or in the SDK and around it.
- `asyncio.Queue()` with no `maxsize`; `Channel.CreateUnbounded`; a list used as a work buffer.
- A readiness check that queries the shared database or a third-party API.
- `session.commit()` followed by `publisher.publish(` (dual write).
- Several outbox relays sharing rows with `SKIP LOCKED` while consumers need per-key order; a relay transaction open across the publish.
- A readiness flag flipped in lifespan shutdown (it runs after the HTTP drain), or drain timeouts that add up past the grace period.
- A charge keyed on the order rather than on a persisted payment attempt.
- A new table, bucket or directory with no retention or purge job.
- A flag check with no owner or expiry recorded where flags are defined.
- `Database.Migrate()` or a destructive schema change in the same deploy as the code that needs it.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "Every call has a timeout." | `ruff check --select S113` clean; the timeout values in code, with the budget they come from. | "httpx has a default." |
| "Retries are safe." | The call is idempotent by contract or sends a stable idempotency key; a test shows a non-retryable error (4xx) is attempted once. | "Retries are configured." |
| "Duplicates are harmless." | A test that delivers the same message twice and asserts one effect. | A unique message id that nothing checks. |
| "It sheds load." | A load test or test that saturates the bound and shows fast 429/503, not growing latency. | A queue with a large `maxsize`. |
| "Shutdown is graceful." | A test or local run: send SIGTERM mid-request, the request completes, the process exits within the grace period. | A signal handler that exists. |
| "It can roll back." | The previous version runs against data written by the new one (test or staging step). | "We have a rollback button." |

## References
- [references/rules.md](references/rules.md): full entries for REL-1 to REL-16 with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/timeouts-and-retries.md](references/timeouts-and-retries.md): budgets, deadline propagation, backoff formulas, retry budgets, idempotency keys, stamina and `AddStandardResilienceHandler` configuration. Open when writing any remote call.
- [references/overload-and-queues.md](references/overload-and-queues.md): load shedding, bounded queues, metastable failures, circuit breakers, bulkheads, outbox. Open when adding a queue, worker or consumer.
- [references/health-and-rollouts.md](references/health-and-rollouts.md): liveness and readiness, graceful shutdown, two-phase deploys, static stability, feature flags. Open when touching probes, shutdown, deploys or flags.
- [references/slos-and-alerting.md](references/slos-and-alerting.md): SLIs, error budgets, the burn-rate table, runbooks, postmortems. Open when defining alerts or writing up an incident.
