---
name: instrumenting-code
description: Use when adding or changing log statements, metrics, traces or spans, logging configuration, or telemetry exporters, when writing a new code path that does I/O or handles a request, job or message, and when reviewing code for what it logs.
---

# Instrumenting code

Telemetry exists so that someone who has never seen this code can answer "what happened to this request,
and why" during an incident, from data alone. That rules out most of what gets written by default: prose
log lines with values baked into the string, the same exception logged at four layers, metrics labelled
by user id, and an access token in the debug output. Instrument for the questions an on-call engineer
will ask: one rich, structured event per unit of work, correlated by trace id, with names a dashboard
can rely on, and nothing in it that would be a breach if the log store leaked.

## When to use
- Adding or editing any `log.*`, `logger.*`, `_logger.Log*` call, a metric instrument, or a span.
- Writing a new endpoint, consumer, scheduled job or outbound client.
- Configuring logging, OpenTelemetry, sampling or exporters.
- Reviewing a diff that logs request data, user data, credentials, or exception details.

## When not to use
- Which exceptions to catch and how to classify them: `handling-errors`. This skill covers how the one
  handled failure is recorded.
- SLO and alert design: `building-reliable-services` (REL-7). This skill produces the signals those use.

## Process
1. **Name the questions.** For the code path, write down what on-call needs to know: did it succeed, how
   long did it take, which tenant, which dependency was slow, which branch ran. Done when every field you
   plan to emit answers one of those questions.
2. **Reuse the context.** Find the existing logger, tracer, meter and request context in the codebase.
   Done when the new code uses them and adds no second logging setup or ad hoc correlation id.
3. **Emit structured events.** Constant message, values as fields, OTel semantic-convention names where one
   exists. Done when `ruff check --select G,LOG` (Python) or CA2254 (.NET) is clean on the diff and no
   value is interpolated into a message.
4. **Choose the level and the place.** Done when each failure is logged once, where it is handled, at a level
   that matches the action it needs (OBS-7), and the request's wide event carries the outcome (OBS-8).
5. **Check for sensitive data.** Done when no secret, token, password, full card number, or unneeded personal
   data reaches a log, span attribute or metric label, and redaction is configured at the logger rather than
   trusted to each call site (OBS-6).
6. **Check the cost.** Done when no metric label is unbounded (user id, raw URL, email, exception message)
   and latency is a histogram (OBS-4, OBS-5).
7. **Look at the output.** Run the path once (test or local) and read the actual emitted lines and spans.
   Done when you have seen the JSON, the trace id is present, and the fields read correctly.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- OBS-6: Never log secrets, tokens, credentials or unneeded personal data; redact at the logger.
- OBS-1: Log structured events with a constant message and values as fields, never interpolated strings.
- OBS-2: Carry trace context on every log and span, and propagate it across HTTP calls and message queues.
- OBS-8: Emit one wide, canonical event per request or unit of work with everything known about it.
- OBS-7: Match the level to the action: ERROR means a human should look; expected client errors are not errors.
- OBS-5: Keep metric labels bounded; put high-cardinality detail in traces and events.
- OBS-4: Measure RED for services and USE for resources; record latency as histograms.
- OBS-3: Use OpenTelemetry semantic-convention names for attributes and metrics.
- OBS-9: Stamp every signal with `service.version` and record every deploy as an event.
- OBS-10: Sample so that errors and slow requests are always kept, and compute SLO metrics before sampling.
- OBS-11: Prove the no-sensitive-data rule with a canary token that a scheduled scan searches for.

Log an exception once, at the boundary that handles it: that rule is ERR-7 and applies here unchanged.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "An f-string is more readable." | It bakes the values into one string, so nothing can filter, group or redact by field, and it formats even when the level is disabled. Use fields. |
| "It's only at DEBUG." | DEBUG gets turned on in production during incidents, and that is exactly when the token goes to the log store. Secrets never get logged at any level. |
| "We need the full request body to debug." | You need the fields that explain the outcome. A full body is a PII store with no access controls and no retention policy. |
| "Log it here too, just in case." | Five copies of one failure, each with partial context, is noise that hides which layer decided. Add context by raising; log once at the handler. |
| "User id as a label makes the dashboard useful." | It creates a time series per user and the metrics bill grows without bound. Put user id on the span and the wide event. |
| "Average latency is fine for now." | Averages hide the tail that users feel. A histogram costs the same to emit. |
| "Our own attribute names are clearer." | They break every dashboard, vendor integration and cross-service query that expects `http.response.status_code`. |
| "Sampling at 1% saves money." | Uniform head sampling throws away 99% of errors too. Keep errors and slow traces; sample the boring successes. |

## Red flags
- `log.info(f"...")`, `logger.error("..." + x)`, `"...".format(` or `%` inside a log call; `$"..."` inside `_logger.Log*`.
- `token`, `password`, `secret`, `authorization`, `api_key`, `cookie`, `set-cookie` appearing as a log field or span attribute, or a whole `request.headers`, `request.json()` or settings object being logged.
- A provider's free-text error field (`error_description`, `message`, `detail`) logged or put in an exception message; log the enumerated code instead.
- `raise SomeError(f"...{resp.text}")` or `{response.content}` / `{body}` in an exception message: whoever catches and logs it writes the body to the logs.
- `except ...: log.exception(...); raise` in a layer that does not handle the error.
- `log.error` for a 404, a validation failure, or a declined card.
- Metric labels named `user_id`, `email`, `url`, `path` with raw ids, `error_message`, `request_id`.
- `structlog.processors.dict_tracebacks` or `show_locals=True` in production logging config (frame locals hold tokens and bodies).
- `print(` in service code; `logging.basicConfig` inside a library module; a second logger configuration.
- A new HTTP client or consumer with no span, or a publish that doesn't inject `traceparent` into headers.
- Latency recorded with a gauge or as a computed average.
- `trace_id` generated by hand (`uuid4()`) next to an OTel setup.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "Logs are structured." | `ruff check --select G,LOG` or CA2254/CA2017 clean on the diff, and a sample of the JSON output. | "We use structlog." |
| "No secrets are logged." | A redaction processor/redactor configured at the logger, a test that logs an object containing a secret and asserts the output is redacted. | Reading the call sites once. |
| "Requests are traceable across services." | A trace showing the span from the producer and consumer (or caller and callee) under one trace id. | `trace_id` present on the caller's logs. |
| "Metric cardinality is bounded." | Every label's value set is listed and finite (route template, status class, dependency name). | "It's only a few hundred users." |
| "The instrumentation works." | The emitted line or span from a run in this session. | The code compiles. |

## References
- [references/rules.md](references/rules.md): full entries for OBS-1 to OBS-11 with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/structured-logging.md](references/structured-logging.md): structlog and stdlib JSON setup, redaction processors, .NET message templates, `[LoggerMessage]`, redaction, wide events, levels. Open when configuring or writing logs.
- [references/otel-conventions.md](references/otel-conventions.md): current stable HTTP and database attribute names, context propagation over HTTP and queues, resource attributes, sampling. Open when adding spans or propagation.
- [references/metrics.md](references/metrics.md): RED and USE, histogram choice, label cardinality, naming. Open when adding a metric or a dashboard query.
