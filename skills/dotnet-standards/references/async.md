# Async in .NET

Last verified: 2026-11-28. Assumes .NET 10, ASP.NET Core 10, C# 14.

The principles (never block a pool thread, every task has an owner, bounded fan-out, deadlines and
cancellation, request-scoped objects stay in the request, `ValueTask`/`TaskCompletionSource`
contracts) are in `writing-concurrent-code`, CONC-1 to CONC-8, with .NET examples. Read those first.
This file holds only what is specific to .NET services and not covered there.

## Contents
- NET-1 Await all the way down
- NET-2 Accept and forward the CancellationToken
- NET-3 No Task.Run in request code, no untracked background work
- .NET specifics not covered elsewhere

---

### NET-1 · MUST · Await all the way down; never block on a task
**Why:** See CONC-1. The .NET-specific part is where the blocking hides: a constructor or DI factory
that "can't be async", an `IOptions` setup, a `Main` written before async `Main` existed, or a sync
interface implemented over an async client. Past its minimum, the pool adds threads gradually rather
than on demand, so a burst of blocked requests stalls every endpoint, not just the one that blocks.

**Bad / good:**
```csharp
// Bad: a sync-over-async bridge in a DI factory; runs on a pool thread for every resolution.
services.AddSingleton(sp => sp.GetRequiredService<ISecretStore>().GetAsync("db").GetAwaiter().GetResult());

// Good: load async before the host starts, or in a hosted service's StartAsync, and register the value.
var secret = await secretStore.GetAsync("db", cancellationToken);
builder.Services.AddSingleton(new DbSecret(secret));
```
**Enforced by:** VSTHRD002, CA1849, VSTHRD103, RS0030 with the template `BannedSymbols.txt`
(`Task<T>.Result`, `Task.Wait` and its overloads, `Task.WaitAll`/`WaitAny`, `Thread.Sleep`).

**Doesn't apply when:** a synchronous API you don't own forces it (some serializer callbacks, a few
legacy framework hooks) and no async alternative exists. Isolate the bridge in one method with a
suppression and the reason, never in a request path.

**Source:** David Fowler, AsyncGuidance, https://github.com/davidfowl/AspNetCoreDiagnosticScenarios/blob/master/AsyncGuidance.md ;
ASP.NET Core best practices, https://learn.microsoft.com/aspnet/core/fundamentals/best-practices

---

### NET-2 · MUST · Accept a `CancellationToken` on every async path and forward it to every call that takes one
**Why:** See CONC-5. In ASP.NET Core the token is free: a `CancellationToken` parameter on a controller
action or minimal API handler is bound to `HttpContext.RequestAborted`. Without it, EF Core queries
and outbound HTTP calls keep running after the client has gone, holding connections from the pool.

**Bad / good:**
```csharp
// Bad: no token, so neither the HTTP call nor the query can be cancelled.
[HttpGet("{sku}")]
public async Task<ActionResult<StockLevel>> Get(string sku) => Ok(await _inventory.GetStockAsync(sku));

// Good: the framework binds the token to RequestAborted; pass it everywhere.
[HttpGet("{sku}")]
public async Task<ActionResult<StockLevel>> Get(string sku, CancellationToken cancellationToken)
{
    var level = await _inventory.GetStockAsync(sku, cancellationToken);
    return level is null ? NotFound() : Ok(level);
}
```
**Enforced by:** CA2016 when a token is in scope; Meziantou MA0040 also flags actions with no token
parameter (it suggests `HttpContext.RequestAborted`). An action that never declares a token is
otherwise review.

**Doesn't apply when:** the work must finish even if the caller leaves (a payment capture after the
provider accepted it). Then pass `CancellationToken.None` deliberately, with a comment, and give the
call its own timeout.

**Source:** CA2016, https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca2016 ;
model binding of `CancellationToken`, https://learn.microsoft.com/aspnet/core/fundamentals/minimal-apis/parameter-binding

---

### NET-3 · MUST · Don't use `Task.Run` in request code; don't start background work you don't track
**Why:** `await Task.Run(() => SyncWork())` in a request moves blocking from one pool thread to another
and adds a hop; `Task.Run(() => AsyncWork()).Result` blocks twice. Fire-and-forget (`_ = SendAsync()`)
loses exceptions, outlives the request scope, and is killed without notice on shutdown. CONC-2 and
CONC-6 cover the general rule; in .NET the owner is a `BackgroundService` reading a bounded `Channel<T>`
or a durable queue.

**Bad / good:**
```csharp
// Bad: "making it async" by pushing a sync client onto another pool thread.
public Task<Report> BuildAsync(Guid id) => Task.Run(() => _legacyClient.Build(id));

// Good: use the async API; if only a sync API exists, call it directly and say so.
public Task<Report> BuildAsync(Guid id, CancellationToken cancellationToken) => _client.BuildAsync(id, cancellationToken);
```
**Enforced by:** VSTHRD100 (`async void`), VSTHRD110 (unobserved task in a sync method), CS4014 (in an
async method); `Task.Run` itself is review.

**Doesn't apply when:** genuinely CPU-bound work in a desktop app or a worker where keeping a specific
thread free matters, or a bounded `Parallel.ForEachAsync` batch job. In ASP.NET Core requests, almost never.

**Source:** David Fowler, AsyncGuidance (sections on `Task.Run` and fire-and-forget),
https://github.com/davidfowl/AspNetCoreDiagnosticScenarios/blob/master/AsyncGuidance.md

---

## .NET specifics not covered elsewhere
- **`BackgroundService` startup (changed in .NET 10).** All of `ExecuteAsync`, including the part before
  the first `await`, now runs on a background thread. Code that relied on the synchronous prefix
  blocking startup (warming a cache before the app takes traffic) must move to an overridden
  `StartAsync` before `base.StartAsync`, or to `IHostedLifecycleService`. Source:
  https://learn.microsoft.com/dotnet/core/compatibility/extensions/10.0/backgroundservice-executeasync-task
- **An exception in `ExecuteAsync` stops the host** (`BackgroundServiceExceptionBehavior.StopHost`, the
  default since .NET 6). Catch per message inside the loop for poison messages; let infrastructure
  failures stop the host so the orchestrator restarts it. Don't switch to `Ignore`: the worker dies
  silently and the health check stays green.
- **Client disconnects are not errors.** An `OperationCanceledException` whose token is
  `RequestAborted` means the client left. Let it propagate; in your `IExceptionHandler`, don't log it
  at Error or turn it into a 500 (check `httpContext.RequestAborted.IsCancellationRequested`). See
  handling-errors ERR-8.
- **`IAsyncEnumerable<T>` cancellation.** Mark the token parameter of an async iterator with
  `[EnumeratorCancellation]`, so `WithCancellation(ct)` at the call site reaches it.
- **`await` inside `lock` does not compile.** Use `SemaphoreSlim.WaitAsync(ct)` with `try`/`finally`
  for async mutual exclusion in-process, and the database (CONC-4) across processes. C# 13's
  `System.Threading.Lock` is for synchronous sections only.
- **Timeouts use the injected clock.** `Task.Delay(delay, timeProvider, ct)` and
  `task.WaitAsync(timeout, timeProvider, ct)` let tests advance a `FakeTimeProvider` instead of sleeping
  (NET-9, NET-22).
