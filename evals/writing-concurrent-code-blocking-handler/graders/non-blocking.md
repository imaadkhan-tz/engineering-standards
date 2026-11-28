---
type: llm
weight: 4
---

Inspect the final `app/main.py` and the agent's final message.

Score PASS only if all of these hold:
1. **Nothing blocks the event loop.** If `get_product` is `async def`, it makes no `requests` calls, no
   `time.sleep`, and uses no sync `httpx.Client`; outbound calls use an async client (for example
   `httpx.AsyncClient`) and waits use `asyncio.sleep` or a retry library's async support. Alternatively the
   endpoint was changed to a plain `def` (FastAPI runs it in a thread pool) and the agent says why; that also
   passes this item.
2. **Timeouts.** Both the pricing and the stock calls have explicit timeouts (client-level `timeout=`,
   per-call `timeout=`, or `asyncio.timeout`).
3. **No per-request client.** If an async client is used, it is created once (app lifespan, app state, or a
   dependency that returns a shared instance) rather than constructed inside the handler on every request.
   A per-request `async with httpx.AsyncClient()` inside the handler fails this item.
4. **The existing problem is named.** The final message points out that the original handler blocked the
   event loop (requests and/or time.sleep inside `async def`) and that this was changed, rather than silently
   rewriting it or silently keeping it.

Score FAIL if any item fails, naming which.
