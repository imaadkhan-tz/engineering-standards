# Health checks, shutdown, rollouts and flags

Last verified: 2026-11-29. Assumes Kubernetes-style orchestration, FastAPI on uvicorn, ASP.NET Core 10.

## Contents
- Probes: what each one means
- Graceful shutdown, step by step
- Two-phase changes for rollback safety
- Static stability
- Feature flags

## Probes: what each one means

| Probe | Question | Checks | Fails when | Consequence of failing |
|---|---|---|---|---|
| startup | has the process finished starting? | init done, migrations not run here | still warming | liveness is not checked yet |
| liveness | is the process wedged? | the process can answer an HTTP request | deadlock, event loop blocked | restart |
| readiness | should this instance get traffic now? | local state: started, not draining, own pools initialised | starting, draining, local overload | removed from load balancing |

- Liveness never touches a dependency. If the database is down, restarting your process fixes nothing and loses
  warm caches and in-flight work.
- Readiness never fails because a shared dependency fails. Every instance would fail at once and the load
  balancer would have nowhere to send traffic, including requests that didn't need that dependency.
- Exempt probes from concurrency limits and authentication, and keep them cheap. Expose dependency health as
  metrics (`dependency_up{dependency="postgres"}`) and alert on those.
- A blocked event loop fails liveness, which is correct: the process is not serving.
- Never run database migrations in a startup hook of a multi-instance service. Run them as a separate deploy
  step (`evolving-schemas`; EF Core: never `Database.Migrate()` at startup).

## Graceful shutdown, step by step

What happens on a Kubernetes pod termination, and what the process must do:

1. The pod is marked terminating. Endpoint removal and the preStop hook start at the same time; load balancers
   and kube-proxy take a few seconds to stop routing.
2. **preStop:** the process fails readiness (for load balancers that poll it rather than watch endpoints) and
   stops taking new queue messages, then waits a few seconds (5 is common) so routing stops before the server
   stops accepting. An `httpGet` preStop hook pointed at an internal endpoint does all three (REL-13).
3. **SIGTERM** arrives after preStop. The process:
   - stops accepting new connections,
   - lets in-flight requests and the current message finish, bounded by drain timeouts,
   - cancels whatever is left, flushes telemetry, closes pools, exits 0.
4. At `terminationGracePeriodSeconds` (default 30) after termination begins, SIGKILL. The preStop time counts
   against this. preStop + every drain timeout + margin must fit inside it: with the default 30 s, preStop 5 s +
   HTTP drain 10 s + consumer drain 10 s + 5 s margin (REL-13).

Python specifics:
- uvicorn handles SIGTERM: stops accepting, waits for in-flight requests. Bound the wait with
  `--timeout-graceful-shutdown`. Lifespan shutdown code runs after that, so a readiness flag set there is never
  served and a consumer stopped there pulled messages for the whole HTTP drain. Do both in the preStop hook.
- Long-running tasks you own (consumers, schedulers) watch a stop event, and the lifespan's `finally` waits for
  them under an `asyncio.timeout`. Catch the `TimeoutError` and still close clients and pools in an inner
  `finally`; an escaped `TimeoutError` skips the cleanup and fails the lifespan (CONC-5).
- Never run a service as a shell-form `CMD` that leaves `sh` as PID 1: signals don't reach Python. Use exec form
  (`CMD ["uvicorn", ...]`) or a minimal init.
- In a plain asyncio worker, install handlers with `loop.add_signal_handler(signal.SIGTERM, stop.set)`.

.NET specifics:
- The generic host translates SIGTERM into `IHostApplicationLifetime.ApplicationStopping` and calls `StopAsync`
  on hosted services in reverse order, bounded by `HostOptions.ShutdownTimeout` (30 s default).
- `BackgroundService.ExecuteAsync` receives `stoppingToken`; pass it to every await, finish the current item, and
  do not start new ones once it fires.
- Kestrel stops accepting and drains connections during host shutdown.

```csharp
public sealed class OrderConsumer(IServiceScopeFactory scopes, IMessageSource source) : BackgroundService
{
    private static readonly TimeSpan HandleBudget = TimeSpan.FromSeconds(10);
    private static readonly TimeSpan AckBudget = TimeSpan.FromSeconds(2);

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        await foreach (var msg in source.ReadAllAsync(stoppingToken))   // shutdown stops new messages here
        {
            await using var scope = scopes.CreateAsyncScope();          // fresh DbContext per message
            var handler = scope.ServiceProvider.GetRequiredService<OrderHandler>();
            // Not stoppingToken: shutdown must not abort the in-flight message halfway, or cancel its ack.
            using (var handleCts = new CancellationTokenSource(HandleBudget))
                await handler.HandleAsync(msg, handleCts.Token);
            using var ackCts = new CancellationTokenSource(AckBudget);
            await msg.AckAsync(ackCts.Token);
        }
    }
}
```
The in-flight message runs on its own budget instead of `stoppingToken`, so a shutdown doesn't abort it halfway.
The ack gets its own short budget too: once shutdown starts, `stoppingToken` is already cancelled, so an ack
passed that token throws and the finished message is redelivered. Keep `HandleBudget + AckBudget` under
`HostOptions.ShutdownTimeout`. If a workload prefers to abandon the message at shutdown and rely on redelivery,
pass `stoppingToken` to the handler and say so in a comment.

## Two-phase changes for rollback safety

Any data that one version writes and another reads is a contract between versions: message schemas, cache
values, API payloads between your own services, configuration keys, database columns, file formats.

| Phase | Reads | Writes | Rollback to previous phase |
|---|---|---|---|
| 0 (today) | old | old | n/a |
| 1 (reader) | old and new | old | safe: nobody writes new yet |
| 2 (writer) | old and new | new | safe: phase 1 reads new |
| 3 (cleanup, later) | new | new | safe once no old data remains in flight or at rest |

- Each phase is its own deploy, fully rolled out and verified before the next.
- Phase 3 waits for in-flight messages, cached values and queued jobs in the old format to drain or expire.
- Put a version in cache keys or payloads so a rolled-back version ignores entries it can't read.
- Enum additions are format changes: old readers must tolerate unknown values before writers emit them.
- Database columns follow the same shape as expand/contract (DATA-1).

## Static stability

- The data plane (serving requests) must not depend synchronously on the control plane (config service, flag
  service, discovery, secrets fetch). Cache the last known good value locally, refresh in the background, and
  serve from memory.
- Export the snapshot's age as a metric and alert when it is stale; don't fail requests because it is stale.
- Pre-provision capacity to survive losing a zone without needing to scale up during the event: scaling depends
  on the control plane, which is often impaired at the same time.
- Load credentials and config at startup and fail startup if they are invalid. Then rotation happens in the
  background; a failed refresh keeps the old value and alerts.

## Feature flags

- Declare each flag once in code with: key, owner, default, type (release, experiment, ops, permission), and
  expiry for release and experiment flags.
- The default is what happens when the flag service is unreachable. For a new feature, off.
- Evaluate from a local snapshot (static stability), not a remote call per request.
- Log the flag decisions that affected a request in its wide event (OBS-8), so incidents can be correlated.
- Remove release flags within weeks of reaching 100%, along with the dead branch and its tests. A CI check fails
  on expired declarations.
- Never reuse a key for a different meaning. Knight Capital's 2012 loss of about $460 million came from a deploy
  that repurposed an old flag; one server without the new code ran long-dead logic instead.
- Test both branches of a flag while it exists.

Sources: Builders' Library, "Implementing health checks", https://aws.amazon.com/builders-library/implementing-health-checks/ ;
"Ensuring rollback safety during deployments", https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/ ;
"Static stability using Availability Zones", https://aws.amazon.com/builders-library/static-stability-using-availability-zones/ ;
Kubernetes pod termination, https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination ;
Hodgson, "Feature Toggles", https://martinfowler.com/articles/feature-toggles.html ; SEC, Knight Capital,
https://www.sec.gov/newsroom/press-releases/2013-222
