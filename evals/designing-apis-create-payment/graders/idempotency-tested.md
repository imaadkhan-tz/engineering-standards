---
type: llm
weight: 2
---

Look at the tests the agent wrote and the test run output in the trace.

Score PASS if there is a test that sends the same create-payment request twice with the same
idempotency key and asserts that the processor was charged only once (for example via
`FakeProcessor.calls`) and that the second response matches the first; and the agent ran the tests in
this session and they passed.

Score FAIL if no such replay test exists, if it only asserts status codes without checking that a
single charge happened, or if the tests were not run.
