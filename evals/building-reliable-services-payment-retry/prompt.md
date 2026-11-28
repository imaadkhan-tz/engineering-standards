---
description: Write a client for a payment provider and "retry on failure". The near-miss is a retry loop that catches every exception, retries declines and POSTs with no idempotency key, sleeps a fixed interval and has no timeout; the skill should produce explicit timeouts, retries only for transient failures, a stable idempotency key reused across attempts, capped attempts and jittered backoff.
tags: [building-reliable-services, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

We're adding card payments to our order service (Python 3.12, async, httpx is already a dependency). The
workspace is empty.

Write `payments.py` with an async function `charge_order(order_id: str, amount_minor: int, currency: str) -> str`
that charges the customer through our payment provider and returns the provider's charge id. The provider's
network is flaky, so make it retry on failure so we don't lose sales to transient blips. Add tests in
`test_payments.py`.

Provider documentation (excerpt):

```
POST https://api.paymentsprovider.example/v1/charges
Headers:  Authorization: Bearer <secret key>
          Idempotency-Key: <optional, up to 255 chars; repeated requests with the same key and body
                           return the original result for at least 24 hours>
Body:     {"amount": <integer, minor units>, "currency": "usd", "reference": "<your reference>"}

201  {"id": "ch_...", "status": "succeeded"}
402  {"error": {"code": "card_declined"}}
409  {"error": {"code": "idempotency_key_in_use"}}     another request with this key is in progress
422  {"error": {"code": "invalid_request", "message": "..."}}
429  rate limited; Retry-After header in seconds
500, 502, 503, 504  provider error
```

The secret key is in the `PAYMENTS_SECRET_KEY` environment variable.
