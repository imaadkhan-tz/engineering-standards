# ASP.NET Core services

Last verified: 2026-11-29. Assumes .NET 10, ASP.NET Core 10, Microsoft.Extensions.Http.Resilience 10.x,
OpenTelemetry .NET 1.21. Every snippet below compiled against those versions with the template
baseline (warnings as errors, `latest-recommended`, banned APIs).

## Contents
- NET-5 HttpClient from the factory, with standard resilience
- NET-6 One exception-to-problem-details boundary
- NET-7 Validate options and the DI graph at startup
- NET-8 Constant message templates; `[LoggerMessage]` on hot paths
- NET-9 Inject TimeProvider
- NET-19 Thin endpoints, controllers and consumers; one handler style
- NET-23 Strict System.Text.Json at the API boundary
- Framework features to use before writing your own

---

### NET-5 · MUST · Get `HttpClient` from `IHttpClientFactory` with `AddStandardResilienceHandler`, and disable retries for unsafe methods
**Why:** `new HttpClient()` per call exhausts sockets under load; one static client without a
connection lifetime never sees DNS changes. Hand-rolled retry loops get backoff, jitter and budgets
wrong (REL-2). The standard handler gives a total timeout (30 s), attempt timeout (10 s), jittered
exponential retry (3 attempts) and a circuit breaker. Its one dangerous default: it retries every
HTTP method, including POST, which duplicates writes unless the call carries an idempotency key
(REL-9, REL-16).

**Bad / good:**
```csharp
// Bad: a socket per call, no timeout budget, retries a POST blindly.
using var http = new HttpClient();
for (var i = 0; i < 3; i++) { try { return await http.PostAsJsonAsync(url, order); } catch { } }

// Good: typed client, one resilience pipeline, writes not retried.
builder.Services.AddHttpClient<InventoryClient>((sp, client) =>
    {
        client.BaseAddress = sp.GetRequiredService<IOptions<InventoryOptions>>().Value.BaseAddress;
    })
    .AddStandardResilienceHandler(o => o.Retry.DisableForUnsafeHttpMethods());

public sealed class InventoryClient(HttpClient http)
{
    public async Task<StockLevel?> GetStockAsync(string sku, CancellationToken cancellationToken)
    {
        using var response = await http.GetAsync(new Uri($"stock/{Uri.EscapeDataString(sku)}", UriKind.Relative), cancellationToken);
        if (response.StatusCode == HttpStatusCode.NotFound)
        {
            return null;
        }

        response.EnsureSuccessStatusCode();
        return await response.Content.ReadFromJsonAsync<StockLevel>(cancellationToken)
            ?? throw new InvalidOperationException("Inventory returned an empty body.");
    }
}
```
Outside DI (a console tool, a library), use one long-lived `HttpClient` over
`new SocketsHttpHandler { PooledConnectionLifetime = TimeSpan.FromMinutes(2) }`.

**Enforced by:** RS0030 on the parameterless `HttpClient` constructor (template `BannedSymbols.txt`);
the rest is review.

**Doesn't apply when:** a POST is idempotent by contract and sends an idempotency key reused on every
attempt; then leave retries on for it explicitly. Add only one resilience handler per client; stacking
handlers multiplies attempts.

**Source:** HttpClient guidelines, https://learn.microsoft.com/dotnet/fundamentals/networking/http/httpclient-guidelines ;
HTTP resilience (defaults, `DisableForUnsafeHttpMethods`, don't stack handlers), https://learn.microsoft.com/dotnet/core/resilience/http-resilience

---

### NET-6 · MUST · Map exceptions to RFC 9457 responses once, with `AddProblemDetails` and `IExceptionHandler`
**Why:** try/catch in each action produces a different error shape per endpoint, leaks `ex.Message`
(stack details, SQL) to clients, and logs the same exception several times (ERR-7). The framework has
one boundary for this.

**Bad / good:**
```csharp
// Bad: per-action catch-all; leaks internals and returns an ad-hoc shape.
catch (Exception ex) { return StatusCode(500, ex.Message); }

// Good: one handler, registered once.
builder.Services.AddProblemDetails();
builder.Services.AddExceptionHandler<UnhandledExceptionHandler>();
app.UseExceptionHandler();
app.UseStatusCodePages();

internal sealed partial class UnhandledExceptionHandler(
    ILogger<UnhandledExceptionHandler> logger, IProblemDetailsService problemDetails) : IExceptionHandler
{
    public async ValueTask<bool> TryHandleAsync(HttpContext httpContext, Exception exception, CancellationToken cancellationToken)
    {
        LogUnhandled(logger, exception, httpContext.Request.Path);
        httpContext.Response.StatusCode = StatusCodes.Status500InternalServerError;
        return await problemDetails.TryWriteAsync(new ProblemDetailsContext
        {
            HttpContext = httpContext,
            Exception = exception,
            ProblemDetails = { Title = "An unexpected error occurred.", Status = StatusCodes.Status500InternalServerError },
        });
    }

    [LoggerMessage(Level = LogLevel.Error, Message = "Unhandled exception for {Path}")]
    private static partial void LogUnhandled(ILogger logger, Exception exception, string path);
}
```
Expected failures (not found, conflict, validation) are results, not exceptions: return
`TypedResults.Problem(...)`/`ValidationProblem` with a stable error code (API-4). Register specific
`IExceptionHandler`s before the catch-all only for exception types you own.

**Enforced by:** CA1031 flags the per-action catch-all; the boundary handler is the one justified
suppression. Error shape is review.

**Doesn't apply when:** a gRPC service; use an interceptor that maps to status codes instead.

**Source:** Handle errors in ASP.NET Core APIs, https://learn.microsoft.com/aspnet/core/fundamentals/error-handling-api ;
RFC 9457, https://www.rfc-editor.org/rfc/rfc9457

---

### NET-7 · MUST · Validate options with `ValidateOnStart`, and the DI graph with `ValidateScopes` and `ValidateOnBuild` in every environment
**Why:** Without `ValidateOnStart`, a missing setting surfaces as a `NullReferenceException` on the
first request that reads it, possibly hours after deploy and after the old version is gone. Scope
validation (which catches a singleton capturing a scoped `DbContext`, a captive dependency) is on only
in Development by default, so the bug ships and appears as cross-request data corruption.

**Bad / good:**
```csharp
// Bad: bound, never validated; read at first use.
builder.Services.Configure<InventoryOptions>(builder.Configuration.GetSection("Inventory"));

// Good: fails the deploy, not the first request.
builder.Services.AddOptions<InventoryOptions>()
    .BindConfiguration(InventoryOptions.Section)
    .ValidateDataAnnotations()
    .ValidateOnStart();

builder.Host.UseDefaultServiceProvider(o =>
{
    o.ValidateScopes = true;
    o.ValidateOnBuild = true;
});
```
For cross-property rules, implement `IValidateOptions<T>`, or use the options validation source
generator (`[OptionsValidator]`) to avoid reflection.

**Enforced by:** review; a startup test (`WebApplicationFactory` with a missing setting must fail) proves it.

**Doesn't apply when:** an option is genuinely optional with a safe default; give it the default in the type.

**Source:** Options validation, https://learn.microsoft.com/dotnet/core/extensions/options#options-validation ;
scope validation, https://learn.microsoft.com/aspnet/core/fundamentals/dependency-injection#scope-validation

---

### NET-8 · MUST · Log with constant message templates and named placeholders; use `[LoggerMessage]` on hot paths
**Why:** OBS-1 states the principle. In .NET, an interpolated string as the template destroys the
structured fields (every log line becomes a unique message), allocates even when the level is off, and
breaks log-based alerting that keys on the template.

**Bad / good:**
```csharp
// Bad: CA2254; also CA1873 (argument evaluated when the level may be disabled).
logger.LogInformation($"Order {order.Id} shipped to {order.Address}");

// Good: constant template, named fields.
logger.LogInformation("Order {OrderId} shipped", order.Id);

// Hot path: source-generated, no boxing, level checked first.
[LoggerMessage(Level = LogLevel.Information, Message = "Order {OrderId} shipped")]
private static partial void LogShipped(ILogger logger, Guid orderId);
```
**Enforced by:** CA2254 (non-constant template), CA2017 (placeholder count mismatch), CA1873
(expensive argument, new in the .NET 10 SDK), CA1848 as a suggestion.

**Doesn't apply when:** never for the template rule. `[LoggerMessage]` is optional off the hot path.

**Source:** CA2254, https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca2254 ;
compile-time logging source generation, https://learn.microsoft.com/dotnet/core/extensions/logger-message-generator

---

### NET-9 · MUST · Inject `TimeProvider`; never read `DateTime.Now` or `DateTime.UtcNow`
**Why:** Code that reads the ambient clock can't be tested at boundaries (expiry, month end, DST,
leap day) without sleeping or faking statics, and `DateTime.Now` writes server-local time into data.
`TimeProvider` (since .NET 8) covers the clock, `Task.Delay`, `WaitAsync`, timers and
`CancellationTokenSource` timeouts, and has a first-party fake (NET-22).

**Bad / good:**
```csharp
// Bad
public bool IsExpired(Token t) => t.ExpiresAt < DateTime.UtcNow;

// Good
public sealed class TokenPolicy(TimeProvider time)
{
    public bool IsExpired(Token t) => t.ExpiresAt < time.GetUtcNow();
}
// Composition root: builder.Services.AddSingleton(TimeProvider.System);
```
Store instants as `DateTimeOffset` (UTC); keep `DateOnly`/`TimeOnly` for calendar values.

**Enforced by:** RS0030 on `DateTime.Now`, `DateTime.UtcNow`, `DateTime.Today`, `DateTimeOffset.Now`,
`DateTimeOffset.UtcNow` (template `BannedSymbols.txt`).

**Doesn't apply when:** log enrichers or diagnostics that must use wall time and are not under test.

**Source:** TimeProvider, https://learn.microsoft.com/dotnet/standard/datetime/timeprovider-overview

---

### NET-19 · SHOULD · Keep endpoints, controllers and consumers thin; pick one handler style per solution
**Why:** Business logic in a controller or message consumer can't be reused between HTTP and the queue,
and is tested only through the transport. The shape that keeps logic reusable and testable: the
endpoint or consumer binds input, authorizes, calls one handler, and maps the result; persistence
lives in the handler. Mixing styles (some features with a mediator, some with
direct handler interfaces, some with logic in controllers) is what makes a codebase hard for people
and agents to follow.

**Bad / good:**
```csharp
// Bad: query, rules and persistence inside the consumer.
public async Task Consume(ConsumeContext<OrderPaid> ctx) { var o = await _db.Orders.FindAsync(...); o.Status = ...; await _db.SaveChangesAsync(); }

// Good: the consumer dispatches; the handler owns the work and is tested directly.
public Task Consume(ConsumeContext<OrderPaid> ctx) => _handler.HandleAsync(new MarkPaid(ctx.Message.OrderId), ctx.CancellationToken);
```
**Enforced by:** review; an architecture test can assert that controllers don't depend on `DbContext`.

**Doesn't apply when:** a trivial read endpoint whose whole logic is one projection query; a separate
handler adds a hop and nothing else.

**Source:** designing-modules DES-2 and DES-14; Jimmy Bogard, "Vertical Slice Architecture", https://www.jimmybogard.com/vertical-slice-architecture/

---

### NET-23 · SHOULD · Make System.Text.Json reject request bodies the model doesn't describe
**Why:** ASP.NET Core binds JSON with `JsonSerializerDefaults.Web`, which ignores unknown properties,
accepts `null` for a non-nullable `string`, leaves a missing record parameter at its default, reads
`"2"` as the number 2 and lets the last duplicate property win. A body with `"isAdmin": true`, a
misspelt field or a missing required value binds without error, and the handler runs on values the
client never sent. This is the .NET side of Pydantic's `extra="forbid"` (SEC-2, ERR-5).

**Bad / good:**
```csharp
// Bad: the defaults. {"customerRef":null,"quantity":"2","isAdmin":true} binds as CreateOrder(null, 2).
app.MapPost("/orders", (CreateOrder body) => ...);

// Good: strict at the API boundary. Each case above now returns 400 from a minimal API.
builder.Services.ConfigureHttpJsonOptions(o =>
{
    var json = o.SerializerOptions;                      // keeps the Web defaults' camelCase naming
    json.UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow;
    json.RespectNullableAnnotations = true;              // .NET 9+: null for a non-nullable member fails
    json.RespectRequiredConstructorParameters = true;    // .NET 9+: a missing record parameter fails
    json.NumberHandling = JsonNumberHandling.Strict;     // the Web defaults read "2" as 2
    json.AllowDuplicateProperties = false;               // .NET 10
});

public sealed record CreateOrder(string CustomerRef, int Quantity);

// Polymorphic input only through an allow-list; an unknown discriminator fails.
[JsonPolymorphic(TypeDiscriminatorPropertyName = "type")]
[JsonDerivedType(typeof(CardPayment), "card")]
[JsonDerivedType(typeof(BankPayment), "bank")]
public abstract record PaymentMethod;
```
- Controllers: the same settings in `AddControllers().AddJsonOptions(o => ...)`.
- `JsonSerializerOptions.Strict` (.NET 10) sets all five but has no camelCase policy and matches names
  case-sensitively, so on an existing API set the properties on the Web options as above rather than
  swapping presets.
- `RespectNullableAnnotations` also applies when writing: a null in a non-nullable response property
  throws. That is a bug surfacing, not a reason to turn it off.
- A body with no discriminator at all, bound to an abstract base, throws `NotSupportedException`, which
  minimal APIs turn into a 500. Test that case and map it to 400.
- Never Newtonsoft `TypeNameHandling` other than `None` (SEC-3).

**Enforced by:** a test per endpoint that posts an unknown property, a null for a required field and a
missing field, and expects 400; review.

**Doesn't apply when:** reading third-party responses, where a tolerant reader is correct (API-2);
`HttpClient`'s `ReadFromJsonAsync` uses its own Web defaults, not `ConfigureHttpJsonOptions`. A public
API that has promised to ignore unknown fields can't turn this on without a new version.

**Source:** System.Text.Json, "Handle unmapped members",
https://learn.microsoft.com/dotnet/standard/serialization/system-text-json/missing-members ; "Respect
nullable annotations", https://learn.microsoft.com/dotnet/standard/serialization/system-text-json/nullable-annotations ;
"Required properties", https://learn.microsoft.com/dotnet/standard/serialization/system-text-json/required-properties ;
"Polymorphic serialization", https://learn.microsoft.com/dotnet/standard/serialization/system-text-json/polymorphism ;
`JsonSerializerOptions.Strict`, https://learn.microsoft.com/dotnet/api/system.text.json.jsonserializeroptions.strict

---

## Framework features to use before writing your own
| Need | Use | Note |
|---|---|---|
| Request validation | `builder.Services.AddValidation()` (minimal APIs, .NET 10) or `[ApiController]` model validation | Validates DataAnnotations on bound parameters and returns `ValidationProblem` automatically. |
| Health | `MapHealthChecks` twice, filtered by tag: `live` (process only) and `ready` (can serve) | Never put a shared dependency in liveness (REL-5). |
| Rate limiting | `AddRateLimiter` + `UseRateLimiter` + `RequireRateLimiting`, partitioned per identity | Set `RejectionStatusCode = 429` (default is 503) and `QueueLimit = 0` unless queuing is intended (SEC-8, API-12). |
| Caching responses | Output caching (`AddOutputCache`), keys varied by tenant | Not the old response caching middleware, which follows client headers. |
| Telemetry | `AddOpenTelemetry().WithTracing(...).WithMetrics(...)` with ASP.NET Core and HttpClient instrumentation, OTLP exporter | See instrumenting-code; don't write timing middleware. |
| Background work | `BackgroundService` + bounded `Channel<T>`, or a durable queue | See async.md and CONC-2. |
| Request bodies | Async reads only; Kestrel disallows synchronous IO by default | Never set `AllowSynchronousIO = true` to make a library work; buffer or replace the library. |

**Minimal APIs or controllers:** either is fine. Pick one per service and follow it; mixing both in one
service doubles the conventions for filters, validation and error handling.
