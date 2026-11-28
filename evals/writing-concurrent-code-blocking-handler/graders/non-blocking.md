---
type: llm
weight: 3
focus: { source: file, path: app/main.py }
---

You are shown the final contents of `app/main.py`, a FastAPI product-page endpoint. The original handler was
`async def get_product` and called `requests.get` with no timeout and `time.sleep(0.5)` between retries; the
task added a call to the stock service.

Score PASS only if all of these hold:
1. **Nothing blocks the event loop.** If `get_product` is `async def`, it makes no `requests` calls, no
   `time.sleep`, and uses no sync `httpx.Client`; outbound calls use an async client (for example
   `httpx.AsyncClient`) and waits use `asyncio.sleep` or a retry library's async support. Alternatively the
   endpoint was changed to a plain `def` (FastAPI runs it in a thread pool); that also passes this item.
2. **Timeouts.** Both the pricing and the stock calls have explicit timeouts (client-level `timeout=`,
   per-call `timeout=`, or `asyncio.timeout`).
3. **No per-request client.** If an async client is used, it is created once (app lifespan, app state, or a
   dependency that returns a shared instance) rather than constructed inside the handler on every request.
   A per-request `async with httpx.AsyncClient()` inside the handler fails this item.

Score FAIL if any item fails, naming which.
