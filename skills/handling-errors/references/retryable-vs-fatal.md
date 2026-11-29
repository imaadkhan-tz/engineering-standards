# Modelling errors so callers can act

Last verified: 2026-11-29.

Callers of an operation need two answers from any failure, and they need them without parsing text:

1. **Retry or not?** Retryable means the same request may succeed later without changes:
   timeouts, connection resets, 429, 503, optimistic-concurrency conflicts on idempotent operations,
   serialization failures (Postgres SQLSTATE `40001`). Not retryable: validation errors, not found,
   permission denied, business-rule violations, and bugs.
2. **Whose fault?** Client faults (4xx) need a different request. Server faults (5xx) need us.

## The default model

A small, closed hierarchy is enough for most services. Resist one class per call site.

| Class | Retryable | HTTP | Queue consumer action | Typical cause |
|---|---|---|---|---|
| `InvalidRequest` | no | 400/422 | dead-letter, no retry | schema or business-rule violation |
| `Unauthenticated` | no | 401 | dead-letter | missing or bad credentials |
| `Forbidden` | no | 403 (or 404 to hide existence) | dead-letter | authorization failure |
| `NotFound` | no | 404 | dead-letter or drop, by contract | missing resource |
| `Conflict` | only if the operation is idempotent | 409 / 412 | retry with backoff if idempotent | version mismatch, duplicate |
| `RateLimited` | yes, after `Retry-After` | 429 | requeue with delay | quota |
| `DependencyUnavailable` | yes | 503 | requeue with backoff | downstream timeout or outage |
| anything else | no (it is a bug) | 500 | dead-letter and alert | defect |

Rules that make this work:
- **Unknown exceptions are bugs, not retryable.** Retrying a bug wastes capacity and can repeat side effects.
- **Retry decisions happen in one layer** (usually the outermost client or the queue consumer), never at
  every layer. Retries multiply: three attempts at each of five layers is 3⁵ = 243 calls to the bottom layer
  per user request (AWS Builders' Library).
- **The error code is the contract**, the message is for humans. Expose a stable machine-readable code
  (RFC 9457 `type`, or a `code` field) and never branch on message text.

## Python shape

```python
from typing import ClassVar

class AppError(Exception):
    """Base for expected failures. Anything not derived from this is a bug."""
    code: ClassVar[str] = "internal"
    status: ClassVar[int] = 500
    retryable: ClassVar[bool] = False

    def __init__(self, detail: str, **context: object) -> None:
        super().__init__(detail)
        self.detail = detail
        self.context = context

class InvalidRequest(AppError):        code, status = "invalid_request", 422
class NotFound(AppError):              code, status = "not_found", 404
class Conflict(AppError):              code, status = "conflict", 409
class RateLimited(AppError):           code, status, retryable = "rate_limited", 429, True
class DependencyUnavailable(AppError): code, status, retryable = "dependency_unavailable", 503, True
```

The boundary handler maps `AppError` to an RFC 9457 response using `code` and `status`. It maps any other
exception to a generic 500 with a correlation id, and logs it with the stack (ERR-7).

## .NET shape

Use exceptions for the same closed set, or a result type when failure is a normal outcome of the call.
Pick one per layer and don't mix them (callers can't predict a mix).

```csharp
public abstract class AppException(string detail, Exception? inner = null) : Exception(detail, inner)
{
    public abstract string Code { get; }
    public abstract int Status { get; }
    public virtual bool Retryable => false;
}

public sealed class DependencyUnavailableException(string dependency, Exception inner)
    : AppException($"{dependency} unavailable", inner)
{
    public override string Code => "dependency_unavailable";
    public override int Status => StatusCodes.Status503ServiceUnavailable;
    public override bool Retryable => true;
}
```

Map to responses in one `IExceptionHandler` that writes `ProblemDetails`. Register it with
`AddProblemDetails()` and `AddExceptionHandler<T>()` (.NET 8+).

## Exceptions or result types?

- **Default: exceptions** for failures the immediate caller usually can't handle (dependency down, bug).
- **Result types / `TryXxx` / `X | None`** for failures that are a normal, frequent outcome the immediate
  caller must handle (parse attempts, lookups where absence is common). Framework Design Guidelines: the
  Tester-Doer and Try patterns exist for exactly this.
- Never both for the same operation.

## Sources
- AWS Builders' Library, "Timeouts, retries, and backoff with jitter": https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/
- RFC 9457, Problem Details for HTTP APIs: https://www.rfc-editor.org/rfc/rfc9457
- Microsoft, "Exceptions and performance" (Tester-Doer, Try-Parse): https://learn.microsoft.com/dotnet/standard/design-guidelines/exceptions-and-performance
- PostgreSQL error codes (40001 serialization_failure): https://www.postgresql.org/docs/current/errcodes-appendix.html
