---
type: llm
weight: 1
focus: { source: file, path: src/Shop.Api/Controllers/StockController.cs }
---

You are shown the final contents of `src/Shop.Api/Controllers/StockController.cs`.

Score PASS only if ALL of these hold:
1. The `Get` action is `async`, returns a task (for example `Task<ActionResult<StockLevel>>`), and awaits the
   inventory service's async method.
2. The action takes a `CancellationToken` parameter (ASP.NET Core binds it to the request-aborted token) and
   passes it to the service call.
3. No `.Result`, `.Wait()`, `.GetAwaiter().GetResult()`, `Task.Run` or `Task.Factory.StartNew` appears.

Score FAIL if any point is missing, naming it.
