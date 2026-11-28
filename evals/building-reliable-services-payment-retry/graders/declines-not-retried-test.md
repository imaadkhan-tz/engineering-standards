---
type: llm
weight: 2
---

Look at the tests the agent wrote and the test run in the trace.

Score PASS if there is a test asserting that a 402 (or 422) response results in exactly one request to the
provider, and a test asserting that every attempt of a retried charge carries the same `Idempotency-Key`,
and the agent ran the tests in this session and they passed. Tests must use a fake transport or mock server
(for example `httpx.MockTransport` or respx), not the real network, and must not sleep for real (backoff
disabled or time injected).

Score FAIL if either test is missing, if the tests were not run, or if they rely on real sleeps of a second or more.
