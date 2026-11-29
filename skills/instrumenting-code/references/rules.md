# Observability rules: full entries

Last verified: 2026-11-28. Assumes Python 3.12+, structlog 26.x, OpenTelemetry Python SDK 1.3x,
OpenTelemetry semantic conventions 1.4x (HTTP and database conventions stable), .NET 10 with
Microsoft.Extensions.Logging and OpenTelemetry .NET.

## Contents
- OBS-1 Structured events, constant messages
- OBS-2 Trace context everywhere
- OBS-3 Semantic-convention names
- OBS-4 RED, USE, histograms
- OBS-5 Bounded metric labels
- OBS-6 No secrets or unneeded personal data
- OBS-7 Levels match actions
- OBS-8 One wide event per unit of work
- OBS-9 service.version and deploy markers
- OBS-10 Sampling that keeps errors
- OBS-11 Canary-token scanning

---

### OBS-1 · MUST · Log structured events with a constant message and values as fields
**Why:** An interpolated message is a unique string per call, so log tools can't group, count or filter by
value, redaction processors can't see the values, and the string is formatted even when the level is off.
A constant event name with fields makes every value queryable (`order_id = "o_123"`) and every event countable.

**Bad / good:**
```python
log.info(f"Charged {customer_id} {amount} for order {order_id}")      # Bad (ruff G004)

log = structlog.get_logger()
log.info("payment.charged", customer_id=customer_id, order_id=order_id, amount_minor=amount.minor)  # Good

# stdlib logging without structlog: lazy args or `extra`, rendered by a JSON formatter.
logger.info("payment charged", extra={"order_id": order_id, "amount_minor": amount.minor})
```
```csharp
_logger.LogInformation($"Charged {customerId} for order {orderId}");                  // Bad (CA2254)
_logger.LogInformation("Charged {CustomerId} for order {OrderId}", customerId, orderId); // Good

// Hot paths: source-generated, no boxing, no parsing at runtime (CA1848 suggests this).
[LoggerMessage(Level = LogLevel.Information, Message = "Charged {CustomerId} for order {OrderId}")]
static partial void LogCharged(ILogger logger, string customerId, string orderId);
```
**Enforced by:** ruff `G001`, `G002`, `G003`, `G004` (format, `%`, concatenation and f-strings in logging
calls; matched heuristically on logger names, extend with `lint.logger-objects`), `LOG015` (root logger
calls); .NET `CA2254` (template must be a static expression), `CA2017` (placeholder count mismatch), `CA1848`
(use `LoggerMessage`).

**Doesn't apply when:** a CLI's human-facing output. That is user interface, not logging; write it to stdout
with `print` or `Console` in the CLI layer only.

**Source:** structlog, "Logging Best Practices", https://www.structlog.org/en/stable/logging-best-practices.html ;
Microsoft, "Compile-time logging source generation",
https://learn.microsoft.com/dotnet/core/extensions/logger-message-generator ; CA2254,
https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca2254

---

### OBS-2 · MUST · Carry trace context on every log and span, and propagate it across HTTP and queues
**Why:** Without a shared trace id, the logs of one request across three services are three unrelated
streams, and an incident turns into timestamp matching. The usual break is the queue: the producer's trace
ends at `publish`, and the consumer starts a new one.

**Bad / good:**
```python
# Bad: publish without context; the consumer's work is orphaned.
await broker.publish("order.placed", body=payload)

# Good: inject W3C traceparent into message headers; extract it in the consumer.
from opentelemetry.propagate import extract, inject

headers: dict[str, str] = {}
inject(headers)                                   # adds traceparent (and tracestate, baggage if set)
await broker.publish("order.placed", body=payload, headers=headers)

async def on_message(msg: Message) -> None:
    ctx = extract(msg.headers)
    with tracer.start_as_current_span("order.placed process", context=ctx, kind=SpanKind.CONSUMER):
        await handle(msg)
```
Add `trace_id` and `span_id` to every log record (structlog processor in
[structured-logging.md](structured-logging.md); in .NET, `ActivityTrackingOptions` or the OTel logging
provider does it). HTTP propagation is automatic with the httpx, FastAPI, ASP.NET Core and HttpClient
instrumentations; queues usually need the explicit inject and extract above.

**Enforced by:** review; a test that publishes and consumes and asserts the same trace id.

**Doesn't apply when:** the hop crosses a trust boundary inbound (a public client sending `traceparent`).
Accept it as a link or start a new trace, so outsiders can't force sampling decisions or join your traces.

**Source:** W3C Trace Context, https://www.w3.org/TR/trace-context/ ; OpenTelemetry context propagation,
https://opentelemetry.io/docs/concepts/context-propagation/

---

### OBS-3 · SHOULD · Use OpenTelemetry semantic-convention names for attributes and metrics
**Why:** Invented names (`statusCode`, `http_status`, `db`, `endpoint`) mean every dashboard, alert and vendor
integration needs per-service mapping, and cross-service queries silently miss data. The HTTP and database
conventions are stable, so their names won't change under you.

**Bad / good:**
```python
span.set_attribute("status", resp.status_code)          # Bad
span.set_attribute("db", "postgres")                    # Bad (and the old db.system name)

span.set_attribute("http.response.status_code", resp.status_code)   # Good
span.set_attribute("db.system.name", "postgresql")                  # Good
span.set_attribute("error.type", type(exc).__qualname__)            # Good, on failure only
```
Current names are listed in [otel-conventions.md](otel-conventions.md). Prefer the instrumentation library's
spans and add only business attributes (`app.order.id`, `app.tenant.id`) under your own prefix.

**Enforced by:** review.

**Doesn't apply when:** no convention exists for the concept. Use a namespaced name (`app.*` or your
organisation's prefix) and lowercase dot-separated segments, as the conventions do.

**Source:** OpenTelemetry semantic conventions, https://opentelemetry.io/docs/specs/semconv/ ; HTTP spans,
https://opentelemetry.io/docs/specs/semconv/http/http-spans/ ; database spans,
https://opentelemetry.io/docs/specs/semconv/database/database-spans/

---

### OBS-4 · SHOULD · Measure RED for services and USE for resources; record latency as histograms
**Why:** Without rate, errors and duration per route, you can't tell whether a deploy made things worse.
Without utilisation and saturation for pools and queues, you can't tell why. Averages hide the tail: a mean
of 80 ms can sit on a p99 of 4 s. Percentiles can't be aggregated across instances unless you keep the
distribution, which is what histograms do.

**Bad / good:**
```python
# Bad: a gauge holding the last latency, or an average computed in-process.
latency_gauge.set(elapsed)

# Good: one histogram per operation; rate and errors come from its count with attributes.
request_duration = meter.create_histogram("http.server.request.duration", unit="s")
request_duration.record(elapsed, {"http.request.method": "POST", "http.route": "/orders",
                                  "http.response.status_code": 201})
```
The framework instrumentation usually records the HTTP histograms already; add histograms for dependencies
the auto-instrumentation doesn't cover and USE metrics for your own pools and queues (in-use, waiting,
queue age). See [metrics.md](metrics.md).

**Enforced by:** review.

**Doesn't apply when:** counting discrete events with no duration (a counter is right).

**Source:** Wilkie, "The RED Method", https://grafana.com/blog/2018/08/02/the-red-method-how-to-instrument-your-services/ ;
Gregg, "The USE Method", https://www.brendangregg.com/usemethod.html ; SRE book, "Monitoring Distributed
Systems", https://sre.google/sre-book/monitoring-distributed-systems/

---

### OBS-5 · MUST · Keep metric labels bounded; put high-cardinality detail in traces and events
**Why:** Every unique combination of label values is a separate time series. A `user_id` or raw URL label
turns one metric into millions of series, which slows queries, breaks the metrics backend, and multiplies the
bill. Traces and wide events are built for high-cardinality fields; metrics are not.

**Bad / good:**
```python
orders_total.add(1, {"user_id": user.id, "path": request.url.path})           # Bad: unbounded
orders_total.add(1, {"http.route": "/customers/{id}/orders", "outcome": "ok"}) # Good: template, enum
span.set_attribute("app.user.id", user.id)                                     # detail goes here
```
Every label must have a value set you can list: route templates, status classes, dependency names, a
small enum of outcomes. Exception messages, SQL text, tenant ids (beyond a few dozen) and request ids are
not labels.

**Enforced by:** review; a cardinality limit in the SDK or collector (OTel metric views can drop attributes).

**Doesn't apply when:** a known, small set (fewer than about 100 tenants on a dedicated deployment), with the
reason recorded next to the instrument.

**Source:** Prometheus, "Metric and label naming" (labels and cardinality),
https://prometheus.io/docs/practices/naming/#labels ; OpenTelemetry metrics data model,
https://opentelemetry.io/docs/specs/otel/metrics/data-model/

---

### OBS-6 · MUST · Never log secrets, tokens, credentials or unneeded personal data; redact at the logger
**Why:** Log stores have wide read access, long retention, many copies and weak deletion. A bearer token in a
log is a credential leak to everyone who can search logs, and personal data there is subject to privacy law
with no access control. Call-site discipline fails eventually, so redaction belongs in the logging pipeline,
where it applies to every call.

**Bad / good:**
```python
log.debug("token refreshed", token=new_token)                        # Bad
log.info("calling provider", headers=dict(request.headers))          # Bad: Authorization, Cookie
log.info("user signed up", user=user.model_dump())                   # Bad: email, phone, address

log.info("token.refreshed", client_id=client_id, expires_in=resp.expires_in)   # Good: metadata only
log.info("user.signed_up", user_id=user.id)                                    # Good: an opaque id

raise RefreshFailed(f"token endpoint returned {resp.status_code}: {resp.text}")  # Bad: logged upstream
raise RefreshFailed(f"token endpoint returned {resp.status_code}", oauth_error)  # Good: code only

log.warning("token.refresh_failed", error=body.get("error"),
            error_description=body.get("error_description"))  # Bad: free text from the provider
log.warning("token.refresh_failed", partner=partner, status=resp.status_code,
            error=body.get("error"))                          # Good: the enumerated OAuth code
```
An exception message is a log line written by whoever catches it: the handler that logs it, the
framework's error middleware, the error reporter. A response body in an exception message reaches the logs
even when every log call in your function is clean, and token endpoints echo credentials in error bodies.
When you add logging to a function, fix the exception messages it raises in the same change.
Free-text error fields from a third party (OAuth `error_description`, a provider's `message` or `detail`)
are untrusted input that can echo request parameters, so log the enumerated code (`error`, an error type, a
status) and leave the free text out; capping or masking it does not make it safe. When the code alone is
not enough to diagnose a provider, record the free text where access is controlled (a ticket, an
incident note), not in the logs.
Configure a redaction processor (structlog) or `Microsoft.Extensions.Compliance.Redaction` with data
classification attributes (.NET) so that known-sensitive keys are scrubbed even if a call site slips; see
[structured-logging.md](structured-logging.md). Also scrub URLs (query strings carry tokens), exception
messages from HTTP clients (they can include URLs), span attributes, and error-reporter payloads. Turn off
frame locals in rendered tracebacks: structlog's ready-made `dict_tracebacks` includes every frame's local
variables, after redaction has run.

**Enforced by:** `scan_diff` hook (likely secrets); ruff `S105`/`S106` catch hard-coded secrets, not logging
of them; review; OBS-11 canary scanning.

**Doesn't apply when:** a security audit log that must record who did what. It records identifiers and the
action, never credentials, and lives in a store with its own access controls.

**Source:** OWASP Logging Cheat Sheet ("Data to exclude"),
https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html ; OWASP Top 10:2025 A09,
https://owasp.org/Top10/2025/ ; Microsoft, "Data redaction in .NET",
https://learn.microsoft.com/dotnet/core/extensions/data-redaction

---

### OBS-7 · SHOULD · Match the level to the action
**Why:** If 404s and declined cards are logged at ERROR, the error rate is meaningless, alerts on it are noise,
and the real failure is buried. Levels are a routing decision: they say who needs to look.

| Level | Meaning | Examples |
|---|---|---|
| ERROR | a human should look; something failed that shouldn't have | unhandled exception at the boundary, a dependency failure that exhausted retries, data integrity violation |
| WARNING | degraded but handled; look if it trends | a retry succeeded after failures, a fallback used, a budget nearly spent |
| INFO | business-relevant lifecycle | request completed (the wide event), job started and finished, config loaded |
| DEBUG | developer detail, off in production by default | branch decisions, intermediate values (never secrets) |

**Bad / good:**
```python
except OrderNotFound:
    log.error("order not found", order_id=order_id)     # Bad: expected, client's fault
    raise
# Good: the boundary records 404 in the wide event at INFO; nothing at ERROR.
```
**Enforced by:** review.

**Doesn't apply when:** an expected error arrives at an unexpected rate (a spike of 401s may be an attack).
Detect that with a metric and an alert, not by raising the per-event level.

**Source:** Google SRE book, "Monitoring Distributed Systems", https://sre.google/sre-book/monitoring-distributed-systems/ ;
OWASP Logging Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html

---

### OBS-8 · SHOULD · Emit one wide, canonical event per request or unit of work
**Why:** Scattered log lines force the reader to reassemble a request from fragments, and most fragments are
missing when you need them. One event at the end, with everything known (route, status, duration, tenant,
user, flags, dependency timings, retry counts, cache hits, error type, version), answers most incident
questions with a single query and lets you slice by any field.

**Bad / good:**
```python
# Bad: eight lines per request, none with the full picture.
log.info("start"); log.info("got user"); log.info("called pricing"); log.info("done")

# Good: accumulate fields on a context-bound logger or event dict, emit once at the boundary.
structlog.contextvars.bind_contextvars(http_route="/orders", tenant_id=tenant.id)
...
structlog.contextvars.bind_contextvars(pricing_ms=pricing_ms, pricing_retries=attempts, cache_hit=hit)
...
# In middleware, in a finally block:
log.info("http.request", http_response_status_code=status, duration_ms=elapsed_ms,
         error_type=error_type, flags=active_flags)
```
**Enforced by:** review.

**Doesn't apply when:** long-running jobs, which emit start, periodic progress and end events; each still
carries the job id and the accumulated fields.

**Source:** Leach, "Canonical Log Lines", https://brandur.org/canonical-log-lines ; Majors, Fong-Jones,
Miranda, *Observability Engineering* (O'Reilly, 2022), on wide events.

---

### OBS-9 · SHOULD · Stamp every signal with service.version and record every deploy as an event
**Why:** The first question in most incidents is "did something change?". If logs, traces and metrics carry
the build version and every deploy is a marker on the dashboards, a regression is attributable in seconds
instead of argued about for an hour.

**Bad / good:**
```python
resource = Resource.create({"service.name": "orders-api"})                          # Bad: no version

resource = Resource.create({                                                         # Good
    "service.name": "orders-api",
    "service.version": os.environ["GIT_SHA"],          # injected at build time, validated at startup
    "deployment.environment.name": settings.environment,
})
```
Emit a deploy event (to the observability backend's annotation API, or a log event with `event=deploy`) from
the pipeline at the start and end of each rollout, including flag flips that change behaviour.

**Enforced by:** review; the pipeline template.

**Doesn't apply when:** n/a for deployed services.

**Source:** OpenTelemetry resource semantic conventions (service), https://opentelemetry.io/docs/specs/semconv/resource/

---

### OBS-10 · SHOULD · Sample so that errors and slow requests are always kept, and compute SLO metrics before sampling
**Why:** Uniform head sampling at 1% keeps 1% of failures, which is often zero of the ones you need. Metrics
derived from sampled traces undercount everything. Sampling is a cost control for successful, fast,
boring traffic.

**Bad / good:**
```text
Bad:  TraceIdRatioBased(0.01) in every service, and the error-rate panel built from traces.
Bad:  ParentBased(TraceIdRatioBased(0.1)) in services plus a tail sampler that "keeps every error":
      the tail sampler only sees the 10% the SDK kept, so 90% of error traces are already gone.
Good: The SDK default, ParentBased(AlwaysOn), exporting every span to a collector tier. Its tail-sampling
      policies keep 100% of traces with an ERROR status or a duration above the route's SLO threshold,
      and a probabilistic 10% of the rest.
      Error-rate and latency SLIs come from unsampled metrics (histograms), not from traces.
```
Head sampling decides before the outcome is known, so every trace the SDK drops is lost to the tail
sampler too. Tail sampling holds spans in memory until it decides, and all spans of a trace must reach
the same collector instance: route by trace ID (the collector's `loadbalancing` exporter) in front of
the tail-sampling tier. If shipping every span is too expensive, head-sample only high-volume,
low-value routes (health checks, static assets) and accept that their errors live only in metrics and
logs. Logs follow the same rule: if you sample INFO events, never sample WARNING and above, and keep the
wide event for every failed request.

**Enforced by:** review of the collector and SDK configuration.

**Doesn't apply when:** volume is low enough to keep everything. Then keep everything.

**Source:** OpenTelemetry, "Sampling" ("you cannot ensure that all traces with an error within them
are sampled with head sampling alone"), https://opentelemetry.io/docs/concepts/sampling/ ; OpenTelemetry
Collector tail sampling processor (all spans of a trace must reach the same instance),
https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/processor/tailsamplingprocessor

---

### OBS-11 · SHOULD · Prove the no-sensitive-data rule with a canary token that a scheduled scan searches for
**Why:** Redaction rules cover the fields you thought of. A canary is a unique, recognisable fake secret or
fake personal record pushed through the system in smoke tests and evals; a scheduled job searches all logs,
traces and error reports for it and fails on any hit. It catches leaks no reviewer anticipated: an exception
message carrying a request body, a debug dump, a third-party SDK logging headers.

**Bad / good:**
```python
# Good: smoke test sends a request containing the canary in every sensitive field.
CANARY = f"canary-{settings.environment}-7f3a9c"           # unique, never a real value
await client.post("/v1/documents", json={"title": CANARY, "ssn": CANARY},
                  headers={"Authorization": f"Bearer {CANARY}"})
# Scheduled job (outside the service): query the log store for CANARY over the last 24 h; any hit fails
# the job and pages the owning team.
```
**Enforced by:** the scheduled scan; see also `securing-boundaries` for secret handling.

**Doesn't apply when:** no logs leave the process (rare), or no sensitive data enters the service at all.

**Source:** House policy — redaction rules cover only the fields someone listed, so the pipeline needs
an end-to-end test. OWASP Logging Cheat Sheet, "Data to exclude" (what must never be recorded) and
"Verification" (include logging in application and security testing; "ensure the logging is working
correctly and as specified"), https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html
