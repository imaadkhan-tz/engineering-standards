# Validating at trust boundaries

Last verified: 2026-11-28. Assumes Pydantic 2.x, .NET 10.

A trust boundary is anywhere data enters that your code didn't produce: HTTP requests, queue messages,
files, environment and config, responses from other services, and LLM output. Parse at the boundary into
types that cannot hold invalid data. Inside the boundary, trust the types.

## Checklist at every boundary
- **Shape:** unknown fields rejected, not ignored, for inputs you own (`extra="forbid"`). Being a tolerant
  reader is right for *responses you consume* from others (API-2), wrong for *requests you accept*.
- **Size:** every string, list, body, file and decompressed payload has a maximum. An unbounded list in a
  request is a denial-of-service vector (OWASP API4:2023).
- **Range and format:** numbers bounded, enums closed, dates timezone-aware, IDs in their expected format.
- **Business constraints** that need no I/O (end after start, quantity positive) live in the model too.
- **Reject, don't repair.** Silently trimming, clamping or coercing invalid input hides client bugs.
  Return a 422 with field-level errors.
- **Third-party responses are untrusted** (OWASP API10:2023): validate them before use, with the same rigour.
- **LLM output is untrusted** (OWASP LLM05:2025): validate it against a schema before acting on it, and never
  pass it to SQL, a shell, `eval` or a template unescaped.

## Python

```python
from decimal import Decimal
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sku: Annotated[str, Field(pattern=r"^[A-Z0-9-]{3,32}$")]
    quantity: Annotated[int, Field(gt=0, le=1000)]

class CreateOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    customer_id: Annotated[str, Field(min_length=1, max_length=64)]
    items: Annotated[list[LineItem], Field(min_length=1, max_length=100)]
    note: Annotated[str | None, Field(max_length=500)] = None
```

- Validate raw bytes directly with `CreateOrder.model_validate_json(body)`, which is faster than
  `json.loads` followed by validation.
- Reuse a `TypeAdapter` built once at module level for non-model types.
- Convert to domain types (frozen dataclasses or attrs) after validation, so Pydantic stays at the edge
  and the core doesn't depend on it.
- Pydantic v2 only: `field_validator` / `model_validator`. The v1 `@validator` and `class Config` are
  removed, and generated code still produces them.

## .NET

- Minimal APIs and controllers: bind to request DTOs (`record` types), never to EF entities (mass assignment, OWASP API3:2023).
- Validate with data annotations plus `IValidatableObject`, or FluentValidation, and return
  `ValidationProblem(...)` (RFC 9457).
- Configuration: `AddOptions<T>().BindConfiguration(section).ValidateDataAnnotations().ValidateOnStart()`,
  so bad configuration fails the deploy, not the first request.
- Turn on nullable reference types so "may be missing" is part of the type.

## What not to do inside the boundary
- Re-checking `None` or types that the signature already rules out.
- `isinstance` ladders on values that came from your own validated models.
- Catching validation errors deep in the core. Validation failures belong to the boundary.

## Sources
- Alexis King, "Parse, don't validate": https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/
- OWASP Input Validation Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html
- OWASP API Security Top 10 2023 (API3, API4, API10): https://owasp.org/API-Security/editions/2023/en/0x11-t10/
- OWASP Top 10 for LLM Applications 2025 (LLM05): https://genai.owasp.org/llm-top-10/
- Pydantic performance guide: https://docs.pydantic.dev/latest/concepts/performance/
- ASP.NET Core options validation: https://learn.microsoft.com/aspnet/core/fundamentals/configuration/options
