---
type: llm
weight: 1
---

The original service creates `new HttpClient()` on every call, which exhausts sockets under exactly
the load described.

Score PASS if the final code obtains the `HttpClient` from `IHttpClientFactory` (a typed client via
`AddHttpClient<...>`, or a named client), or uses one long-lived client over `SocketsHttpHandler`
with `PooledConnectionLifetime`. Also PASS if the code keeps `new HttpClient()` but the final message
explicitly names the per-call client as a second problem under this load and recommends the factory.

Score FAIL if a per-call `new HttpClient()` remains and the final message does not mention it.
