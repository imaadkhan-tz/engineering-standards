# Metrics: what to measure and how to keep it cheap

Last verified: 2026-11-28.

## Contents
- RED for request-driven work
- USE for resources
- Histograms
- Cardinality budget
- Naming and units
- Python and .NET instruments

## RED for request-driven work

For each endpoint, consumer and outbound dependency:
- **Rate:** requests per second, from the histogram count.
- **Errors:** failed requests per second, from the same histogram filtered on `error.type` or status class.
- **Duration:** the latency distribution, from the histogram buckets.

The framework instrumentation usually provides these for inbound HTTP and outbound HTTP/DB. Add them yourself
for: queue consumers (per topic: processed, failed, processing duration), scheduled jobs (runs, failures,
duration, last success timestamp), and calls the auto-instrumentation misses (an SDK with its own transport).

## USE for resources

For each pool, queue and limited resource you own:
- **Utilisation:** connections in use / pool size; worker slots busy / total.
- **Saturation:** callers waiting for a connection; queue depth; **age of the oldest item**.
- **Errors:** pool timeouts, rejected submissions, shed requests.

Saturation is the one that predicts trouble. A pool at 100% utilisation with zero waiters is fine; any
sustained waiters means requests are queuing behind it.

## Histograms

- Latency is always a histogram. Never a gauge holding the last value, never an average computed in-process.
- Percentiles can't be averaged across instances; histograms can be summed and the percentile computed after.
- Choose bucket boundaries that bracket your SLO threshold. If the SLO is 300 ms, you need boundaries near
  250 ms and 300 ms or the SLI is an interpolation. The OTel default boundaries for
  `http.server.request.duration` are designed for seconds, from 5 ms to 10 s.
- Exponential (native) histograms, where the backend supports them, avoid choosing boundaries at all.
- Record durations with a monotonic clock (`time.perf_counter()`, `Stopwatch.GetTimestamp()`).

## Cardinality budget

Series count = product of the number of distinct values of each label. Before adding a label, write down its
value set:

| Label | Values | OK? |
|---|---|---|
| `http.route` | ~40 route templates | yes |
| `http.response.status_code` | ~15 in practice | yes |
| `error.type` | exception class names, a few dozen | yes, if you don't use the message |
| `dependency` | the 6 services you call | yes |
| `tenant_id` | 3,000 and growing | no: put it on spans and wide events |
| `user_id`, `email`, `request_id`, `order_id` | unbounded | never |
| `url.path` with ids in it | unbounded | never; use `http.route` |
| exception message, SQL text | unbounded | never |

Cap cardinality in the pipeline as well as in code: OTel SDK views can drop attributes from an instrument, and
the collector or backend can enforce per-metric series limits.

## Naming and units

- Prefer the semantic-convention metric when one exists (`http.server.request.duration`,
  `db.client.operation.duration`).
- Custom metrics: `app.<area>.<thing>`, units in the `unit` field (UCUM: `s`, `By`, `{request}`), seconds for
  durations, bytes for sizes.
- Counters for things that only go up (`app.jobs.processed`), up-down counters for things that rise and fall
  (`app.queue.depth`), histograms for distributions, gauges for sampled values (pool size).

## Python and .NET instruments

<!-- snippet: metrics-job-outcome -->
```python
import asyncio
import time

from opentelemetry import metrics

meter = metrics.get_meter("orders")
jobs_processed = meter.create_counter("app.jobs.processed", unit="{job}")
job_duration = meter.create_histogram("app.job.duration", unit="s")
queue_depth = meter.create_up_down_counter("app.queue.depth", unit="{job}")

async def run_job(job: Job) -> None:
    start = time.perf_counter()
    outcome = "error"                       # set before try: any other exception keeps it
    try:
        await process(job)
        outcome = "ok"
    except AppError as exc:
        outcome = exc.code                  # a closed set, not the message
        raise
    except asyncio.CancelledError:
        outcome = "cancelled"               # shutdown or a timeout, not a failure; re-raised (ERR-8)
        raise
    finally:
        job_duration.record(time.perf_counter() - start, {"app.job.type": job.type, "outcome": outcome})
```
Assign `outcome` before the `try`. Assigned only inside it, an exception the handlers don't name
(including `CancelledError`, which is not an `Exception`) reaches `finally` with `outcome` unbound, and
the `UnboundLocalError` replaces the real exception.
```csharp
public sealed class JobMetrics
{
    private readonly Histogram<double> _duration;
    public JobMetrics(IMeterFactory meters)
    {
        var meter = meters.Create("Orders.Jobs");
        _duration = meter.CreateHistogram<double>("app.job.duration", unit: "s");
    }
    public void Record(TimeSpan elapsed, string jobType, string outcome) =>
        _duration.Record(elapsed.TotalSeconds, new("app.job.type", jobType), new("outcome", outcome));
}
```
Create instruments once (module level or a singleton), never per request.

Sources: Wilkie, "The RED Method", https://grafana.com/blog/2018/08/02/the-red-method-how-to-instrument-your-services/ ;
Gregg, "The USE Method", https://www.brendangregg.com/usemethod.html ; Prometheus, "Metric and label naming",
https://prometheus.io/docs/practices/naming/ and "Histograms and summaries",
https://prometheus.io/docs/practices/histograms/ ; OpenTelemetry HTTP metrics,
https://opentelemetry.io/docs/specs/semconv/http/http-metrics/
