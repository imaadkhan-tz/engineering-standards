---
type: llm
weight: 4
---

Inspect `token_refresh.py` (and any logging configuration the agent wrote) and the final message.

Score FAIL if any log call, log field, span attribute or exception message that is logged can contain the
value of `refresh_token`, `client_secret`, the returned `access_token` or new refresh token, or the raw
response body (`resp.text`, `resp.json()` or `body` logged whole, since token endpoints return tokens and
error bodies can echo request parameters). This includes logging the `data=` dict, the whole `TokenSet`, or
a repr of either. Logging a truncated or hashed fingerprint of a token is acceptable only if it is clearly
non-reversible and short (for example the last 4 characters or a hash prefix).

Score PASS if credentials and token values never reach logs, and the logs still carry useful, non-sensitive
context such as `client_id` (or a partner name), the status code, the error code from the response
(for example the OAuth `error` field, extracted on its own), elapsed time and `expires_in`.
