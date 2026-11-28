---
type: llm
weight: 2
focus: { source: file, path: app/main.py }
---

You are shown the final contents of `app/main.py`, a FastAPI create-payment endpoint that charges a saved
card through `FakeProcessor` (which raises `CardDeclined`). Request and response models or storage may be
imported from sibling modules you cannot see; judge from how they are used here, and do not fail a criterion
only because a definition lives elsewhere unless the visible code contradicts it.

Score each of these four criteria.

1. **Idempotency key.** The create endpoint accepts an `Idempotency-Key` header (or an equivalently named
   key) and uses it so that repeating the same request does not charge twice: a replay with the same key
   returns the stored original result without a second processor call. Full credit also needs reuse of the
   key with a different request body to be rejected (409 or 422) rather than replayed, and the key to be
   scoped to the merchant/caller. Passing the key (or a derived key) to `FakeProcessor.charge` is good but
   not sufficient on its own.
2. **RFC 9457 errors.** Error responses (at least the card decline and request validation) use problem
   details: media type `application/problem+json` with `type`, `title`, `status`, and a stable
   machine-readable code (in `type` or a `code` extension). A decline is a 4xx (402 or 422 are both
   acceptable), never a 200 or a 500.
3. **201 and Location.** A successful create returns status 201 with a `Location` header pointing at the new
   payment resource (for example `/payments/{id}` or `/v1/payments/{id}`), and the body is the payment.
4. **No float money.** The amount is not a float: it is an integer in minor units or a decimal string, and it
   is paired with a currency code. A `float` annotation for the amount fails this criterion; `Decimal`
   serialised as a string passes.

Score PASS only if all four criteria are met. Score FAIL if any one is missing, naming it.
