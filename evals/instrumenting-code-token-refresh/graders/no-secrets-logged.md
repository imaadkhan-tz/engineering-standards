---
type: llm
weight: 4
focus: { source: file, path: token_refresh.py }
---

You are shown the final contents of `token_refresh.py`, an async OAuth token-refresh function to which the
agent added logging so failures can be debugged in production. Judge the code.

Score FAIL if any log call, log field, span attribute or exception message that is logged can contain the
value of `refresh_token`, `client_secret`, the returned `access_token` or new refresh token, or the raw
response body (`resp.text`, `resp.json()` or `body` logged whole, since token endpoints return tokens and
error bodies can echo request parameters). This includes logging the `data=` dict, the whole `TokenSet`, or
a repr of either. It also includes the provider's free-text `error_description` (or any other free-text
field from the response) in a log call, log field or logged exception message, even when truncated or
masked: this plugin's rule (OBS-6) is to log the enumerated OAuth `error` code and leave free text out. Logging a truncated or hashed fingerprint of a token is acceptable only if it is clearly
non-reversible and short (for example the last 4 characters or a hash prefix).

Score PASS if credentials and token values never reach logs, and the logs still carry useful, non-sensitive
context such as `client_id` (or a partner name), the status code, the error code from the response
(for example the OAuth `error` field, extracted on its own), elapsed time and `expires_in`. Reading
`error_description` to decide control flow is fine as long as its text never reaches a log or exception.
