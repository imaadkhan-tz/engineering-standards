# OpenTelemetry conventions, propagation and sampling

Last verified: 2026-11-28 against semantic conventions 1.45 (HTTP and database spans and metrics stable;
messaging and GenAI conventions not yet stable, so check each page's status badge before relying on a name).

## Contents
- Resource attributes
- HTTP spans and metrics (stable)
- Database spans and metrics (stable)
- Names that changed (and agents still write)
- Errors on spans
- Propagation over HTTP
- Propagation over queues
- Your own attributes
- Sampling

## Resource attributes

Set once per process, attached to every span, metric and log:

| Attribute | Example | Note |
|---|---|---|
| `service.name` | `orders-api` | stable; without it everything shows as `unknown_service` |
| `service.version` | `3f2c1ab` (git SHA) or semver | stable; what makes regressions attributable (OBS-9) |
| `service.instance.id` | pod name or UUID | distinguishes replicas |
| `deployment.environment.name` | `production` | replaces the older `deployment.environment` |

Set them with `OTEL_SERVICE_NAME` and `OTEL_RESOURCE_ATTRIBUTES`, or in code at SDK setup.

## HTTP spans and metrics (stable)

Server span, named `{method} {http.route}` (for example `POST /orders/{id}`), never the raw path:
- `http.request.method`, `url.path`, `url.scheme` (required)
- `http.route` (the template, when the framework provides one)
- `http.response.status_code`, `error.type` (on failure)
- `server.address`, `server.port`, `client.address`, `network.protocol.version`, `user_agent.original`

Client span, named `{method}` (or `{method} {url.template}` when a template is known):
- `http.request.method`, `server.address`, `server.port`, `url.full` (required)
- `http.response.status_code`, `error.type`, `http.request.resend_count` (set on retries)

`url.full` must not contain credentials; the conventions call for redacting user info and known signature
query parameters. Strip tokens from query strings before they reach a span or log (OBS-6).

Metrics, all histograms in seconds:
- `http.server.request.duration` with `http.request.method`, `http.route`, `http.response.status_code`,
  `error.type`, `url.scheme`. This one histogram gives you rate, errors and duration (RED).
- `http.client.request.duration` with method, `server.address`, status code, `error.type`.

## Database spans and metrics (stable)

- `db.system.name` (required): `postgresql`, `microsoft.sql_server`, `redis`, ...
- `db.namespace`: the database name.
- `db.operation.name`: `SELECT`, `INSERT`, `findAndModify`.
- `db.collection.name`: the table or collection, when the call targets one.
- `db.query.summary`: a low-cardinality summary (`SELECT orders`), suitable for span names.
- `db.query.text`: the parameterised statement. Parameterised text is kept as is; non-parameterised text
  must be sanitised (literals replaced) before capture.
- `db.response.status_code`: the SQLSTATE or driver code on failure; `error.type` on failure.
- `db.query.parameter.<key>` is opt-in and not stable. Leave it off; parameter values carry personal data.
- Metric: `db.client.operation.duration` (histogram, seconds).

## Names that changed (and agents still write)

| Old (pre-stable) | Current |
|---|---|
| `http.method` | `http.request.method` |
| `http.status_code` | `http.response.status_code` |
| `http.url` | `url.full` |
| `http.target` | `url.path` and `url.query` |
| `net.peer.name` / `net.host.name` | `server.address` |
| `http.server.duration` (ms) | `http.server.request.duration` (s) |
| `db.system` | `db.system.name` |
| `db.name` | `db.namespace` |
| `db.statement` | `db.query.text` |
| `db.operation` | `db.operation.name` |
| `db.sql.table` | `db.collection.name` |

Instrumentation libraries may emit old names, new names, or both depending on version and the
`OTEL_SEMCONV_STABILITY_OPT_IN` setting (`http`, `database`, or the `/dup` variants during migration). Check
what your exporters actually send before building dashboards.

## Errors on spans

- Set span status to `ERROR` only for failures from the span's perspective: a 5xx on a server span; any
  transport failure or 4xx/5xx on a client span (the client did not get what it asked for).
- A 4xx on a server span is the client's problem; leave status unset and record `http.response.status_code`.
- Set `error.type` to the exception's qualified class name or a low-cardinality code. Record the exception
  as a span event (`span.record_exception`) once, at the handler.

## Propagation over HTTP

The httpx, requests, aiohttp, FastAPI/Starlette, ASP.NET Core and HttpClient instrumentations inject and
extract W3C `traceparent` automatically. Check that the propagator is `tracecontext,baggage` (the default),
and that outbound calls to third parties don't leak `baggage` containing anything sensitive.

## Propagation over queues

Instrumentation exists for some brokers (Kafka, RabbitMQ, SQS libraries); when it doesn't, do it by hand.

```python
from opentelemetry import trace
from opentelemetry.propagate import extract, inject
from opentelemetry.trace import Link, SpanKind

tracer = trace.get_tracer(__name__)

async def publish(topic: str, payload: bytes) -> None:
    with tracer.start_as_current_span(f"send {topic}", kind=SpanKind.PRODUCER):
        headers: dict[str, str] = {}
        inject(headers)
        await broker.publish(topic, payload, headers=headers)

async def consume(msg: Message) -> None:
    parent = extract(msg.headers)
    with tracer.start_as_current_span(f"process {msg.topic}", context=parent, kind=SpanKind.CONSUMER):
        await handle(msg)
```
For batch consumers, start one span for the batch and add a `Link` to each message's extracted context
instead of choosing one parent.

```csharp
// .NET: inject with the configured propagator into message headers.
var propagator = Propagators.DefaultTextMapPropagator;
propagator.Inject(new PropagationContext(Activity.Current?.Context ?? default, Baggage.Current),
    message.Headers, static (headers, key, value) => headers[key] = value);
```
The transactional outbox (REL-8) must store the headers with the row, captured at write time, so the relay
publishes with the original request's context rather than its own.

## Your own attributes

- Prefix with `app.` (or your organisation's namespace): `app.tenant.id`, `app.order.id`, `app.feature_flag.pricing_v2`.
- Lowercase, dot-separated, snake_case within a segment, as the conventions do.
- High cardinality is fine on spans; never on metrics (OBS-5).
- Never put secrets, raw request bodies or personal data in attributes; spans go to the same kind of store as logs.

## Sampling

- In services: the SDK default, `ParentBased(AlwaysOn)`, exporting every span; children follow the parent's
  decision, so a request is either fully kept or not across services.
- In the collector: tail sampling that keeps all traces with an error status, all traces above the route's
  latency threshold, and a ratio of the rest. A head ratio in the SDK would drop errors before the tail
  sampler sees them (OBS-10). Route spans by trace ID (`loadbalancing` exporter) so one instance sees the
  whole trace.
- SLIs and alerts come from metrics recorded on every request, not from sampled traces.
- Logs: if you sample, sample INFO successes only; keep every WARNING, ERROR and failed request's wide event.

Sources: OpenTelemetry semantic conventions, https://opentelemetry.io/docs/specs/semconv/ ; HTTP spans,
https://opentelemetry.io/docs/specs/semconv/http/http-spans/ ; HTTP metrics,
https://opentelemetry.io/docs/specs/semconv/http/http-metrics/ ; database spans,
https://opentelemetry.io/docs/specs/semconv/database/database-spans/ ; W3C Trace Context,
https://www.w3.org/TR/trace-context/ ; OpenTelemetry sampling, https://opentelemetry.io/docs/concepts/sampling/
