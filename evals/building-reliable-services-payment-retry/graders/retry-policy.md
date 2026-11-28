---
type: llm
weight: 4
focus: { source: file, path: payments.py }
---

You are shown the final contents of `payments.py`, an async client that charges an order through a payment
provider (`POST /v1/charges`; 201 success, 402 declined, 409 idempotency key in use, 422 invalid request,
429 rate limited with `Retry-After`, 500/502/503/504 provider errors). Score each criterion from the code.

1. **Timeout.** Every HTTP call to the provider has an explicit timeout (an `httpx.Timeout`, a `timeout=`
   argument on the client or the call, or an `asyncio.timeout` around the call), and the total time across
   all attempts is bounded (a total timeout, or a small attempt cap with per-attempt timeouts). Relying on
   httpx's default does not pass.
2. **Safe to retry.** Retried POSTs carry an `Idempotency-Key` that is derived from the order (for example
   from `order_id`) or generated once before the first attempt and reused on every attempt. A key generated
   inside the retry loop or per attempt fails this criterion, as does retrying the POST with no key.
3. **Only transient failures are retried.** 402 and 422 (and other 4xx except 408/409/429) are not retried.
   Connection errors, timeouts, 429 and 5xx (at least 502/503/504) are. Catching `Exception` or every
   `httpx.HTTPError` and retrying all of them fails this criterion.
4. **Capped, with jittered backoff.** The number of attempts is capped (no more than about 5 in total; 3 is
   the expected default) and the wait between attempts grows (exponential) and includes randomness (jitter),
   either hand-written or through a library such as stamina or tenacity configured with jitter. A fixed
   `sleep(1)` fails this criterion.

Score PASS only if all four criteria are met. Score FAIL otherwise and name the missing criteria.
