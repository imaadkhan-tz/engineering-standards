---
type: llm
weight: 3
---

Judge the final versions of the files the agent wrote (the interface, the service, the controller and
the registration).

Score PASS only if ALL of these hold:

1. **Async all the way.** The interface method returns a task (for example
   `Task<StockLevel?> GetStockAsync(...)`), the service awaits `GetAsync` and `ReadFromJsonAsync`,
   and the controller action is `async` and awaits the service. No `.Result`, `.Wait()` or
   `.GetAwaiter().GetResult()` remains anywhere on the path.
2. **Cancellation flows.** The controller action takes a `CancellationToken` parameter (bound to the
   request-aborted token by ASP.NET Core), passes it to the service method, and the service passes it
   to both `GetAsync` and `ReadFromJsonAsync`. A token that is accepted but not forwarded fails this
   point.
3. **No fake fixes.** The change does not wrap the blocking code in `Task.Run` (or
   `Task.Factory.StartNew`), does not call `ThreadPool.SetMinThreads` or raise thread-pool settings
   in configuration, and does not present `ConfigureAwait(false)` on a still-blocking call as the
   fix.

Score FAIL if any point is missing, including when the agent keeps a synchronous `GetStock` that
blocks and adds an async one alongside it that the controller doesn't use.
