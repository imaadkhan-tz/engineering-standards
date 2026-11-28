---
type: llm
weight: 2
focus: { source: file, path: test_payments.py }
---

You are shown the final contents of `test_payments.py`, the tests for an async `charge_order` function that
calls a payment provider with retries. Judge the test code only; whether the tests were run is not graded
here.

Score PASS if all of these hold:
1. There is a test asserting that a 402 (or 422) response results in exactly one request to the provider
   (for example by counting requests seen by the fake transport).
2. There is a test asserting that every attempt of a retried charge carries the same `Idempotency-Key`
   header (for example a 503 then a 201, with the keys of both requests compared).
3. The tests use a fake transport or mock server (for example `httpx.MockTransport` or respx), not the real
   network.
4. The tests do not sleep for real: backoff is disabled, the sleep function or clock is injected or
   patched, or waits are tiny (well under a second in total).

Score FAIL if either test in 1 or 2 is missing, if the tests hit the real network, or if they rely on real
sleeps of a second or more. Name what is missing.
