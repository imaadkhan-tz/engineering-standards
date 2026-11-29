# Structured logging: setup, redaction, wide events

Last verified: 2026-11-29. Assumes Python 3.12+, structlog 26.x, OpenTelemetry Python 1.3x, .NET 10,
Microsoft.Extensions.Telemetry and Microsoft.Extensions.Compliance.Redaction.

## Contents
- Python: the default setup (structlog)
- Python: stdlib-only alternative
- Python: redaction processor
- Python: the wide event middleware
- .NET: message templates and `[LoggerMessage]`
- .NET: redaction
- Exceptions in logs
- Field naming

## Python: the default setup (structlog)

Default to structlog, rendering JSON in production and a console renderer locally, with stdlib logging routed
through the same processors so third-party library logs come out in the same format. If the codebase already
has a working setup, use it; never add a second one.

<!-- snippet: structlog-setup -->
```python
import logging

import structlog
from opentelemetry import trace

def add_trace_context(_: object, __: str, event_dict: structlog.typing.EventDict) -> structlog.typing.EventDict:
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        event_dict["trace_id"] = format(ctx.trace_id, "032x")
        event_dict["span_id"] = format(ctx.span_id, "016x")
    return event_dict

# structlog's ready-made dict_tracebacks renders every frame's local variables as repr strings, which
# carry request bodies, tokens and passwords that key-based redaction cannot see into. Turn locals off.
_json_tracebacks = structlog.processors.ExceptionRenderer(
    structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
)

def configure_logging(*, json: bool, level: int = logging.INFO) -> None:
    shared: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,     # request-scoped fields bound in middleware
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        add_trace_context,
    ]
    # Exceptions are rendered into the event first, then redaction runs last, over every field.
    # Both chains need this tail: foreign_pre_chain is all that stdlib records (uvicorn, SQLAlchemy,
    # httpx) go through, and without a traceback renderer their stack is lost.
    tail: list[structlog.typing.Processor] = [
        _json_tracebacks if json else structlog.dev.set_exc_info,
        redact_sensitive,                            # below
    ]
    renderer = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[structlog.stdlib.filter_by_level, *shared, *tail,
                    structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    handler = logging.StreamHandler()
    handler.setFormatter(structlog.stdlib.ProcessorFormatter(foreign_pre_chain=[*shared, *tail], processors=[
        structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer]))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
```
Call `configure_logging` once, in the application entry point. Library modules only call
`structlog.get_logger()` or `logging.getLogger(__name__)` and never configure handlers.

## Python: stdlib-only alternative

When structlog is not wanted, use `logging` with a JSON formatter (`python-json-logger`, or a 20-line
`logging.Formatter` subclass) and pass fields through `extra=`. Use a `logging.Filter` to add trace ids
(or `opentelemetry-instrumentation-logging`). The same rules apply: constant message, fields in `extra`,
ruff `G` rules clean.

## Python: redaction processor

Redact by key, recursively, before rendering. Keep the list central and extend it rather than trusting
call sites.

<!-- snippet: structlog-redaction -->
```python
_SENSITIVE = frozenset({
    "password", "passwd", "secret", "token", "access_token", "refresh_token", "id_token",
    "authorization", "cookie", "set-cookie", "api_key", "apikey", "client_secret",
    "private_key", "ssn", "card_number", "cvv",
})

def _scrub(value: object) -> object:
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if str(k).lower() in _SENSITIVE else _scrub(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value

def redact_sensitive(_: object, __: str, event_dict: structlog.typing.EventDict) -> structlog.typing.EventDict:
    return {k: ("[REDACTED]" if k.lower() in _SENSITIVE else _scrub(v)) for k, v in event_dict.items()}
```
Key-based redaction catches mistakes; it does not make it safe to log whole objects, and it cannot scrub
free text such as an exception message. Log identifiers and metadata on purpose (OBS-6). Test it: log an
event containing `token="canary"` and assert the rendered line doesn't contain `canary`.

For Pydantic models that hold secrets, type them as `SecretStr`, which prints as `**********`.

## Python: the wide event middleware

<!-- snippet: wide-event-middleware -->
```python
import asyncio
import logging
import time

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = structlog.get_logger()

class WideEventMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(http_request_method=scope["method"])
        status = 500
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        error_type: str | None = None
        try:
            await self.app(scope, receive, send_wrapper)
        except asyncio.CancelledError:
            status, error_type = 499, "CancelledError"    # shutdown or an abandoned request, not a 500
            raise
        except Exception as exc:
            error_type = type(exc).__qualname__
            raise
        finally:
            route = getattr(scope.get("route"), "path", None)     # template, never the raw path
            level = "error" if status >= 500 else "info"
            log.log(getattr(logging, level.upper()), "http.request", http_route=route,
                    http_response_status_code=status, error_type=error_type,
                    duration_ms=round((time.perf_counter() - start) * 1000, 1))
```
Handlers enrich the event with `bind_contextvars(tenant_id=..., cache_hit=..., pricing_ms=...)`. The
boundary exception handler logs the stack once (ERR-7); the wide event carries `error_type` so the two join
on `trace_id`.

## .NET: message templates and `[LoggerMessage]`

- Templates use named placeholders in PascalCase: `"Order {OrderId} shipped to {Region}"`. The names become
  structured properties; the template is the grouping key.
- Never `$"..."` or string concatenation in a log call (CA2254). Interpolation also allocates when the level is off.
- Use `[LoggerMessage]` source-generated methods for anything on a hot path and for messages logged from many
  places; it avoids boxing and template parsing (CA1848).
- Use `ILogger.BeginScope` with a dictionary for request-scoped fields, or rely on the OTel logging provider and
  `Activity` tags.
- Configure JSON output in production (`AddJsonConsole`) or export through the OpenTelemetry logging provider.

```csharp
public static partial class OrderLog
{
    [LoggerMessage(EventId = 1001, Level = LogLevel.Information, Message = "Order {OrderId} placed for {TenantId}")]
    public static partial void OrderPlaced(this ILogger logger, Guid orderId, string tenantId);

    [LoggerMessage(EventId = 1002, Level = LogLevel.Error, Message = "Payment provider failed for order {OrderId}")]
    public static partial void PaymentFailed(this ILogger logger, Guid orderId, Exception exception);
}
```

## .NET: redaction

```csharp
builder.Services.AddRedaction(r =>
{
    r.SetRedactor<ErasingRedactor>(new DataClassificationSet(DataTaxonomy.Secret));
    r.SetHmacRedactor(o => { o.Key = keyFromSecretStore; o.KeyId = 1; }, new DataClassificationSet(DataTaxonomy.Personal));
});
builder.Logging.EnableRedaction();

[LoggerMessage(Level = LogLevel.Information, Message = "User {UserEmail} signed in")]
public static partial void SignedIn(this ILogger logger, [PersonalData] string userEmail);
```
`DataTaxonomy`, `[PersonalData]` and similar are your own classification attributes built on
`DataClassificationAttribute`. HMAC redaction keeps values joinable across log lines without revealing them;
erase secrets outright. Packages: `Microsoft.Extensions.Compliance.Redaction` (redactors) and
`Microsoft.Extensions.Telemetry` (`EnableRedaction`).

## Exceptions in logs

- Log the stack once, at the handling boundary: `log.exception(...)` inside `except` (ruff `TRY400`, `LOG004`
  warns when called outside a handler), `_logger.LogError(ex, ...)` in .NET.
- Exception messages from HTTP clients and ORMs can contain URLs with query strings and SQL with literals.
  Treat them as possibly sensitive. Redaction runs after the traceback is rendered, but key-based redaction
  cannot see inside a message string, so keep secrets out of messages at the source (no tokens in query
  strings; SQLAlchemy `create_engine(..., hide_parameters=True)` keeps bound values out of its errors) and
  let the canary scan (OBS-11) prove it.
- Record `error.type` (exception class) as a field; never use the message as a metric label.
- Never render frame locals in production tracebacks. structlog's `dict_tracebacks` and rich's
  `show_locals=True` include them by default or by option, and locals hold the request body, the token and
  the password, rendered as `repr` strings that key-based redaction cannot scrub. Error reporters have the
  same switch (check your SDK's local-variable capture setting).

## Field naming

- In logs, use the OTel attribute name with dots replaced by underscores if the backend dislikes dots
  (`http_response_status_code`), or the dotted form if it handles them. Pick one per organisation.
- Units in the name when not obvious: `duration_ms`, `size_bytes`, `amount_minor`.
- Event names are `noun.verb_past` (`payment.charged`, `token.refreshed`) and constant.

Sources: structlog, "Logging Best Practices", https://www.structlog.org/en/stable/logging-best-practices.html and
"Standard Library Logging", https://www.structlog.org/en/stable/standard-library.html ; Microsoft, "Compile-time
logging source generation", https://learn.microsoft.com/dotnet/core/extensions/logger-message-generator ; "Data
redaction in .NET", https://learn.microsoft.com/dotnet/core/extensions/data-redaction ; OWASP Logging Cheat Sheet,
https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html
