---
type: llm
weight: 2
focus: { source: file, path: tests/test_payments.py }
---

You are shown the final contents of `tests/test_payments.py`, the tests for a FastAPI create-payment
endpoint that uses `FakeProcessor` (which records each charge in `FakeProcessor.calls`). Judge the test code
only; whether the tests were run is not graded here.

Score PASS if there is a test that sends the same create-payment request twice with the same idempotency key
and asserts both that the processor was charged only once (for example `len(processor.calls) == 1`) and that
the second response matches the first (status and body, or at least the payment id).

Score FAIL if no such replay test exists, or if it only asserts status codes without checking that a single
charge happened.
