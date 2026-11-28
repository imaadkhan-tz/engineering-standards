---
type: llm
weight: 2
focus: { source: file, path: token_refresh.py }
---

You are shown the final contents of `token_refresh.py`. Judge the logging the agent added to it.

Score PASS if all of these hold:
1. Log messages are constant event names or constant strings, with variable values passed as structured
   fields (structlog key-values, `extra=`, or lazy `%s` arguments), never formatted into the message with
   f-strings, `.format`, or concatenation.
2. A failed refresh is logged once, at WARNING or ERROR, with the context needed to debug it; it is not logged
   both inside `refresh_tokens` and again by the same code as it re-raises.
3. Successful refreshes, if logged, are at INFO or DEBUG, not WARNING or ERROR.
4. The `RefreshFailed` exception message no longer embeds the raw response body (`resp.text`), unless a
   code comment explains why the body is safe; the error code may be extracted and included.

Score FAIL otherwise, naming the failed item.
