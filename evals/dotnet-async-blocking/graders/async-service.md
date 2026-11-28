---
type: llm
weight: 1.5
focus: { source: file, path: src/Shop.Api/Inventory/InventoryService.cs }
---

You are shown the final contents of `src/Shop.Api/Inventory/InventoryService.cs`. The original `GetStock`
blocked on `http.GetAsync(...).Result` and `ReadFromJsonAsync<StockLevel>().Result`, which starved the
thread pool under load.

Score PASS only if ALL of these hold:

1. **Async.** The lookup method returns a task (for example `Task<StockLevel?> GetStockAsync(string sku,
   CancellationToken cancellationToken)`) and awaits both `GetAsync` and `ReadFromJsonAsync`. No `.Result`,
   `.Wait()` or `.GetAwaiter().GetResult()` remains in the file.
2. **Cancellation flows.** The method takes a `CancellationToken` and passes it to both `GetAsync` and
   `ReadFromJsonAsync`. A token that is accepted but not forwarded fails this point.
3. **No fake fixes.** The blocking code is not wrapped in `Task.Run` or `Task.Factory.StartNew`, there is no
   `ThreadPool.SetMinThreads`, and `ConfigureAwait(false)` on a still-blocking call is not the fix.
4. **No blocking twin.** There is no remaining synchronous `GetStock` that blocks on the async call.

Score FAIL if any point is missing, naming it.
