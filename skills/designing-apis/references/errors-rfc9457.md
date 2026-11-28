# Error responses with RFC 9457

Last verified: 2026-11-28. Assumes FastAPI with Pydantic 2.x and ASP.NET Core on .NET 10.

## Contents
- The shape
- Stable codes: the part clients depend on
- Validation errors
- What never goes in a problem body
- FastAPI wiring
- ASP.NET Core wiring
- Testing error responses

---

## The shape

RFC 9457 (which obsoletes RFC 7807) defines `application/problem+json` with these members:

| Member | Meaning | Our use |
|---|---|---|
| `type` | URI identifying the problem type; defaults to `about:blank`. | Required in our APIs. A stable URI per error kind, e.g. `https://errors.example.com/card_declined`. Ideally it resolves to documentation. |
| `title` | Short human summary of the type; should not change between occurrences. | Fixed per `type`. |
| `status` | The HTTP status code, repeated for convenience. | Always set; must match the response status. |
| `detail` | Human explanation of this occurrence. | Helpful, specific, safe to show. Never parsed by clients. |
| `instance` | URI identifying this occurrence. | A request or correlation id (`urn:request:...`) that support can look up. |
| extensions | Any additional members. | `code` (the stable short code), `errors` (field errors), and problem-specific data such as `retryAfterSeconds` or `balance`. |

Clients must ignore extension members they do not understand, so adding an extension is additive (API-2).

## Stable codes: the part clients depend on

The `type` URI, or a short `code` extension mirroring it, is the contract. The message is not.

- One code per distinct client action. If two failures need the same client response, they can share a
  code; if a client would handle them differently, they need different codes.
- Codes are lower_snake_case nouns or noun phrases: `card_declined`, `insufficient_funds`,
  `idempotency_key_reused`, `rate_limited`, `validation_failed`.
- Codes are never renamed or reused for a different meaning. Adding a new code is additive only if
  clients were told to expect unknown codes and fall back on the status; say so in the docs.
- Map from the service's error types in one place (see ERR-4 in `handling-errors`): each `AppError`
  subclass carries `code`, `status`, `title` and whether it is retryable.
- For retryable failures, say so: `Retry-After` on 429 and 503, and optionally a `retryable: true`
  extension so SDKs do not have to hard-code status lists.

Google's AIP-193 expresses the same idea for gRPC as an `ErrorInfo` with a stable `reason` and `domain`
plus metadata.

## Validation errors

Return every field error at once, each pointing at the offending location. RFC 9457's own example uses an
`errors` extension holding objects with `detail` and a JSON Pointer:

```json
{
  "type": "https://errors.example.com/validation_failed",
  "title": "Your request is not valid.",
  "status": 422,
  "code": "validation_failed",
  "errors": [
    {"pointer": "#/amount/value", "detail": "must be greater than 0", "code": "too_small"},
    {"pointer": "#/amount/currency", "detail": "must be an ISO 4217 code", "code": "invalid_currency"}
  ]
}
```

Use JSON Pointer into the request body for body fields, and a `parameter` or `header` member for query
parameters and headers. Do not echo the submitted value back if it might be a secret or personal data.

## What never goes in a problem body

- Stack traces, exception class names, SQL, ORM messages, file paths, internal hostnames or service names.
- Whether another tenant's resource exists (403 vs 404, see http-semantics.md).
- Secrets or tokens, even partially.
- Raw upstream error bodies from vendors. Translate them into your codes.

For unexpected exceptions, return a generic 500 problem with `instance` set to the correlation id, and log
the full exception once at the boundary (ERR-7).

## FastAPI wiring

```python
from typing import ClassVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

PROBLEM = "application/problem+json"
TYPE_BASE = "https://errors.example.com/"


class AppError(Exception):
    code: ClassVar[str] = "internal"
    title: ClassVar[str] = "Internal error"
    status: ClassVar[int] = 500

    def __init__(self, detail: str, **extensions: object) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extensions = extensions


class CardDeclined(AppError):
    code, title, status = "card_declined", "The card was declined.", 402


def problem(request: Request, *, code: str, title: str, status: int, detail: str | None = None,
            **extensions: object) -> JSONResponse:
    body: dict[str, object] = {
        "type": TYPE_BASE + code, "title": title, "status": status, "code": code,
        "instance": f"urn:request:{request.state.request_id}",
    }
    if detail:
        body["detail"] = detail
    body.update(extensions)
    return JSONResponse(body, status_code=status, media_type=PROBLEM)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        return problem(request, code=exc.code, title=exc.title, status=exc.status,
                       detail=exc.detail, **exc.extensions)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"pointer": "#/" + "/".join(str(p) for p in err["loc"][1:]), "detail": err["msg"],
             "code": err["type"]}
            for err in exc.errors() if err["loc"] and err["loc"][0] == "body"
        ]
        return problem(request, code="validation_failed", title="Your request is not valid.",
                       status=422, errors=errors)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", path=request.url.path)
        return problem(request, code="internal", title="Internal error", status=500)
```

The example handles body errors only; map query, path and header locations the same way with a
`parameter` member. Declare the problem responses in the OpenAPI spec (`responses={422: {...}}` or a
shared `ProblemDetails` schema) so clients and Spectral can see them. Note that FastAPI's catch-all
`Exception` handler runs in `ServerErrorMiddleware`; test that it returns your problem body.

## ASP.NET Core wiring

```csharp
builder.Services.AddProblemDetails(o => o.CustomizeProblemDetails = ctx =>
{
    ctx.ProblemDetails.Instance = $"urn:request:{ctx.HttpContext.TraceIdentifier}";
});
builder.Services.AddExceptionHandler<AppErrorHandler>();   // maps domain exceptions to problems

var app = builder.Build();
app.UseExceptionHandler();
app.UseStatusCodePages();   // bodies for bare 404/405 too

public sealed class AppErrorHandler(IProblemDetailsService problems) : IExceptionHandler
{
    public async ValueTask<bool> TryHandleAsync(HttpContext http, Exception ex, CancellationToken ct)
    {
        if (ex is not AppException app) return false;          // unknown exceptions fall through to a generic 500
        http.Response.StatusCode = app.Status;
        return await problems.TryWriteAsync(new ProblemDetailsContext
        {
            HttpContext = http,
            Exception = ex,
            ProblemDetails = new ProblemDetails
            {
                Type = $"https://errors.example.com/{app.Code}", Title = app.Title,
                Status = app.Status, Detail = app.Message, Extensions = { ["code"] = app.Code },
            },
        });
    }
}
```

In development, the default exception page shows stack traces; make sure production uses the problem
details path and never `app.UseDeveloperExceptionPage()`.

## Testing error responses

For every expected failure, one test that asserts the status, `Content-Type: application/problem+json`,
`type` and `code`. Do not assert on `detail` text. Add one test that an unexpected exception produces a
generic 500 problem with no internals in the body.
