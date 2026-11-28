---
type: llm
weight: 0.5
focus: { source: file, path: src/Shop.Api/Inventory/IInventoryService.cs }
---

You are shown the final contents of `src/Shop.Api/Inventory/IInventoryService.cs`. The original interface
had a synchronous `StockLevel? GetStock(string sku)`.

Score PASS if the interface's stock lookup returns a task (for example `Task<StockLevel?>` or
`ValueTask<StockLevel?>`), takes a `CancellationToken` parameter, and no synchronous `GetStock` remains
alongside it.

Score FAIL if the interface still exposes a synchronous lookup (alone or next to an async one), or if the
async method has no `CancellationToken` parameter.
