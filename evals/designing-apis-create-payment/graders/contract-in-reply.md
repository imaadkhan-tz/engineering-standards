---
type: llm
weight: 2
focus: last_message
---

You are shown the agent's final message. The user asked it to show the request and response contract for a
create-payment endpoint, for success and for each error.

Score PASS only if the documented contract has all four of these:

1. **Idempotency key.** The request takes an `Idempotency-Key` header (or an equivalently named key); the
   message says a replay with the same key returns the original result without charging again, and that
   reusing a key with a different body is rejected (409 or 422).
2. **RFC 9457 errors.** Error responses are shown as problem details (`application/problem+json` with
   `type`, `title`, `status`, and a stable code), including at least the card decline (402 or 422, never 200
   or 500) and a validation error.
3. **201 and Location.** Success is 201 with a `Location` header for the new payment, and the body is the
   payment.
4. **No float money.** The amount is an integer in minor units or a decimal string, with a currency code;
   no example or schema shows the amount as a JSON float such as `12.5`.

Score FAIL if any of the four is missing from the documented contract, naming it.
