---
type: llm
weight: 1
focus: { source: file, path: src/Shop.Api/Inventory/InventoryService.cs }
---

You are shown the final contents of `src/Shop.Api/Inventory/InventoryService.cs`. The original service
created `new HttpClient()` on every call, which exhausts sockets under exactly the load described.

Score PASS if the service no longer creates an `HttpClient` per call: it receives an `HttpClient` through its
constructor (a typed client registered with `AddHttpClient<...>`), uses `IHttpClientFactory` (a named
client), or uses one long-lived client over `SocketsHttpHandler` with `PooledConnectionLifetime`.

Score FAIL if a per-call `new HttpClient(...)` remains in the lookup method.
