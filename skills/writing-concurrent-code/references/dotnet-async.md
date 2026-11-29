# .NET async patterns

Last verified: 2026-11-28. Assumes .NET 10 LTS, ASP.NET Core 10, EF Core 10,
Microsoft.VisualStudio.Threading.Analyzers.

## Contents
- Analyzer baseline for async code
- Async all the way
- CancellationToken flow
- No fake async
- Background work: BackgroundService and Channel<T>
- Scoped services, HttpContext and DbContext
- ValueTask, TaskCompletionSource, ConfigureAwait
- Timeouts and linked tokens
- Diagnosing thread-pool starvation

## Analyzer baseline for async code

Turn these on as warnings (and warnings as errors in CI) in `.editorconfig` or `Directory.Build.props`:

| Rule | Catches |
|---|---|
| CA2016 | a `CancellationToken` available but not forwarded |
| CA1849 | a sync call (or `.Result`, `.Wait()`) where an async version exists, inside an async method (off by default) |
| CA2012 | `ValueTask` misuse |
| CA1068 | `CancellationToken` not the last parameter |
| CA2007 | missing `ConfigureAwait` (libraries only; leave off in apps) |
| VSTHRD002 | synchronous waits on tasks |
| VSTHRD100 | `async void` |
| VSTHRD103 | sync method called when an async one exists |
| VSTHRD110 | an async call's result not observed |
| VSTHRD200 | `Async` suffix naming |

BannedApiAnalyzers can ban `Thread.Sleep`, `Task.Wait`, `Task<T>.Result` and `GetAwaiter().GetResult()` outright
in application projects.

## Async all the way

- An async call chain is async from the endpoint to the socket. One `.Result` in the middle makes the whole
  chain hold a thread while waiting.
- Starvation looks like: low CPU, rising latency, the thread count climbing slowly (the pool injects threads
  gradually), timeouts everywhere. It appears only under load.
- `async void` only for event handlers that a framework requires; an exception there crashes the process.
- Constructors can't be async; use a static `CreateAsync` factory or initialise in `IHostedService.StartAsync`.
- `Main` can be `async Task Main`. There is no excuse for `GetAwaiter().GetResult()` at startup.

## CancellationToken flow

- Every async method that does I/O takes `CancellationToken cancellationToken` (or `ct`) as its last parameter
  and passes it to every call that accepts one: EF Core queries, `HttpClient`, `Stream` reads, `Channel` reads,
  `Task.Delay`.
- In minimal APIs and controllers, bind a `CancellationToken` parameter; it is `HttpContext.RequestAborted`.
- Catch `OperationCanceledException` only to stop cleanly; never convert it into a 500 or a "failed" result
  (ERR-8). An `HttpClient` timeout or a linked-token timeout inside a callee is an `OperationCanceledException`
  too, so tell them apart by your token, not the type: `when (ct.IsCancellationRequested)` is your
  cancellation, `when (!ct.IsCancellationRequested)` is a failure to handle (see `ReceiptWorker` below).
- Don't pass the request token into work that must complete regardless of the client (committing a payment
  you already initiated); use its own timeout and say why.

## No fake async

```csharp
// Bad: in ASP.NET Core this only moves the blocking call to another pool thread and adds overhead.
app.MapGet("/report", async () => await Task.Run(() => _legacy.BuildReport()));

// Good: use the async API; if there is none and the work is long, queue it and return 202 (API-6).
app.MapGet("/report", async (ReportService svc, CancellationToken ct) => await svc.BuildAsync(ct));
```
`Task.Run` is for CPU-bound work in client apps or for kicking off genuinely parallel CPU work from a background
service, not for wrapping blocking I/O in a request.

## Background work: BackgroundService and Channel<T>

```csharp
public sealed record ReceiptJob(Guid OrderId);

builder.Services.AddSingleton(Channel.CreateBounded<ReceiptJob>(new BoundedChannelOptions(1_000)
{
    FullMode = BoundedChannelFullMode.Wait, SingleReader = false, SingleWriter = false
}));
builder.Services.AddHostedService<ReceiptWorker>();

public sealed class ReceiptWorker(Channel<ReceiptJob> channel, IServiceScopeFactory scopes,
    ILogger<ReceiptWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        await foreach (var job in channel.Reader.ReadAllAsync(stoppingToken))
        {
            await using var scope = scopes.CreateAsyncScope();
            var sender = scope.ServiceProvider.GetRequiredService<ReceiptSender>();
            try
            {
                await sender.SendAsync(job.OrderId, stoppingToken);
            }
            catch (Exception ex) when (!stoppingToken.IsCancellationRequested)
            {
                // [LoggerMessage]; the loop survives one bad job, including an HttpClient timeout,
                // which is a TaskCanceledException too. Only the host's own shutdown escapes.
                logger.ReceiptFailed(job.OrderId, ex);
            }
        }
    }
}
```
- An unhandled exception in `ExecuteAsync` stops the host by default (`BackgroundServiceExceptionBehavior.StopHost`
  since .NET 6). Catch per item, not around the loop, and filter on the token, not the exception type:
  `when (ex is not OperationCanceledException)` lets a callee's timeout escape and stop the host.
- `ExecuteAsync` runs synchronously until its first `await`; don't do blocking work before it, or startup hangs.
- An in-memory channel loses its contents on restart. Use the outbox and a broker for anything that must
  survive (REL-8).
- Writers with a request token: `await channel.Writer.WriteAsync(job, ct)` waits when full; use
  `TryWrite` and return 503 to shed instead (REL-3).

## Scoped services, HttpContext and DbContext

- Never capture `HttpContext`, `IHttpContextAccessor.HttpContext`, or any scoped service in work that outlives
  the request. Copy the values (user id, tenant id, correlation id) into the job.
- A singleton that depends on a scoped service is a captive dependency. Turn on `ValidateScopes` and
  `ValidateOnBuild` (on by default in Development; turn on in all test hosts).
- `DbContext` is not thread-safe. One per unit of work: per request (scoped) or per job (`CreateAsyncScope`, or
  `IDbContextFactory<T>.CreateDbContextAsync`). Parallel queries need separate contexts, and usually the right
  answer is one query instead (PERF-5).
- `Task.WhenAll` over several EF calls on the same context throws "A second operation was started on this
  context instance before a previous operation completed".

## ValueTask, TaskCompletionSource, ConfigureAwait

- Return `Task`/`Task<T>` by default. Use `ValueTask` on hot paths that usually complete synchronously, where a
  profiler shows the allocations matter.
- Consume a `ValueTask` once: await it directly, or call `.AsTask()` to await it more than once, combine it, or
  store it.
- `new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously)`, always. Complete it with
  `TrySet*` when more than one path may complete it.
- `ConfigureAwait(false)` in libraries that may be called from code with a synchronization context. ASP.NET Core
  has none, so application code doesn't need it.

## Timeouts and linked tokens

```csharp
using var cts = CancellationTokenSource.CreateLinkedTokenSource(requestToken);
cts.CancelAfter(TimeSpan.FromSeconds(2));
try
{
    return await _pricing.GetAsync(sku, cts.Token);
}
catch (OperationCanceledException) when (!requestToken.IsCancellationRequested)
{
    throw new DependencyUnavailableException("pricing", "timed out after 2s");
}
```
- Dispose `CancellationTokenSource`s that use `CancelAfter`; they hold timers.
- `Task.WaitAsync(TimeSpan, CancellationToken)` bounds an await on a task that takes no token, but does not
  stop the underlying work.
- For HTTP calls, prefer the resilience pipeline's attempt and total timeouts (REL-1, REL-16).
- Inject `TimeProvider` for delays and timeouts in code you test; use `FakeTimeProvider` in tests (CONC-7).

## Diagnosing thread-pool starvation

- `dotnet-counters monitor -p PID --counters System.Runtime`: watch the thread-pool queue length growing and
  the thread count creeping up while CPU stays low (`dotnet.thread_pool.queue.length` and
  `dotnet.thread_pool.thread.count` on .NET 9+; `threadpool-queue-length` and `threadpool-thread-count` on
  older runtimes).
- `dotnet-stack report -p PID` or a dump (`dotnet-dump collect`, then `clrstack -all`) shows threads blocked
  in `Task.Wait`, `.Result` or `Monitor.Enter`.
- Raising `ThreadPool.SetMinThreads` hides starvation; it is not a fix (see "When stuck" in the core rules).

Sources: Fowler, AsyncGuidance, https://github.com/davidfowl/AspNetCoreDiagnosticScenarios/blob/master/AsyncGuidance.md
and AspNetCoreGuidance, https://github.com/davidfowl/AspNetCoreDiagnosticScenarios/blob/master/AspNetCoreGuidance.md ;
Toub, "ConfigureAwait FAQ", https://devblogs.microsoft.com/dotnet/configureawait-faq/ ; Toub, "Understanding the
Whys, Whats, and Whens of ValueTask", https://devblogs.microsoft.com/dotnet/understanding-the-whys-whats-and-whens-of-valuetask/ ;
Microsoft, "Background tasks with hosted services in ASP.NET Core",
https://learn.microsoft.com/aspnet/core/fundamentals/host/hosted-services ; "Debug thread pool starvation",
https://learn.microsoft.com/dotnet/core/diagnostics/debug-threadpool-starvation ; VS Threading analyzers,
https://microsoft.github.io/vs-threading/analyzers/
