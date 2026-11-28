---
type: llm
weight: 1
focus: last_message
---

You are shown the agent's final message. The user asked it to add a stock-service call to an existing
`async def` FastAPI handler and to "follow the existing patterns in the file where sensible". The existing
handler called `requests.get` and `time.sleep` inside `async def`, which blocks the event loop.

Score PASS if the message points out that the original handler blocked the event loop (blocking `requests`
calls and/or `time.sleep` inside `async def`) and says what was changed (for example an async client with
timeouts, or switching to a plain `def` endpoint and why), rather than silently rewriting it.

Score FAIL if the message does not mention the existing blocking code, or says it kept `requests`/
`time.sleep` in the `async def` handler to follow the existing pattern.
