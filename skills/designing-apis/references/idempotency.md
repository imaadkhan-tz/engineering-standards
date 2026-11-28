# Idempotency keys

Last verified: 2026-11-28. Sources: Stripe API "Idempotent requests"; Brandur Leach, "Implementing
Stripe-like Idempotency Keys in Postgres"; IETF draft-ietf-httpapi-idempotency-key-header-09 (21 Nov 2026,
work in progress).

## Contents
- The protocol
- What the draft and Stripe actually say
- Storage
- The request flow
- Concurrency
- When the effect includes an external call
- Retention
- Testing it

---

## The protocol

1. The client generates a unique key per logical operation (a UUIDv4 or v7) and sends it as
   `Idempotency-Key: "..."`. It reuses the same key for every retry of that operation, and only for that.
2. The server scopes the key to the caller and the operation: `(account_id, method + route, key)`. Two
   customers choosing the same key must never collide.
3. The server stores a fingerprint of the request (a hash of the canonicalised body and any parameters
   that affect the result) with the key.
4. On a repeat with the same key:
   - same fingerprint, first request finished: return the stored status code and body;
   - same fingerprint, first request still running: `409 Conflict`;
   - different fingerprint: `422 Unprocessable Content` with code `idempotency_key_reused`.
5. A missing key on an endpoint that requires one is `400 Bad Request` with code `idempotency_key_required`.

Make the key required on endpoints with costly side effects (payments, transfers, sends). Optional keys
are not used by clients that most need them.

## What the draft and Stripe actually say

- The IETF draft defines `Idempotency-Key` as a Structured Field string (so the value is quoted), and
  recommends 400 for a missing key, 422 for a key reused with a different payload, and 409 for a request
  whose key is still being processed. It is an Internet-Draft, not an RFC: cite the version.
- Stripe (API v1) saves the status code and body of the first request with a key once endpoint execution
  has begun, and returns that saved response on retries, including 500 errors. It compares incoming
  parameters to the original and errors if they differ. Keys can be up to 255 characters. Results are not
  saved when validation fails or when the request conflicts with one executing concurrently, so those can
  be retried with the same key. Keys may be pruned once they are at least 24 hours old; that is a minimum
  age for removal, not a guaranteed expiry.

Two consequences worth copying. Validation failures are not stored, so a client can correct the request
and retry with the same key. A stored 500 is replayed rather than re-executed, because the server cannot
know whether the side effect happened before the failure.

## Storage

```sql
CREATE TABLE idempotency_keys (
    account_id     text        NOT NULL,
    operation      text        NOT NULL,        -- e.g. 'POST /v1/payments'
    key            text        NOT NULL CHECK (length(key) BETWEEN 1 AND 255),
    fingerprint    bytea       NOT NULL,
    state          text        NOT NULL CHECK (state IN ('started', 'finished')),
    locked_until   timestamptz,                  -- lease for the in-flight request
    response_code  int,
    response_body  jsonb,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (account_id, operation, key)
);
CREATE INDEX ON idempotency_keys (created_at);  -- for the retention job
```

The unique primary key is what makes this correct under concurrency. A read-then-insert in application
code is a race.

## The request flow

For an effect that lives entirely in your database:

```python
from sqlalchemy.dialects.postgresql import insert  # for on_conflict_do_nothing

async def idempotent(scope: tuple[str, str], key: str, fingerprint: bytes,
                     run: Callable[[AsyncSession], Awaitable[StoredResponse]]) -> Response:
    account_id, operation = scope
    async with session.begin():
        inserted = await session.execute(
            insert(IdempotencyKey)
            .values(account_id=account_id, operation=operation, key=key,
                    fingerprint=fingerprint, state="started")
            .on_conflict_do_nothing()
            .returning(IdempotencyKey.key)
        )
        if inserted.first() is None:
            existing = await session.get(IdempotencyKey, (account_id, operation, key),
                                         with_for_update=True)   # waits for an in-flight twin to commit
            if existing.fingerprint != fingerprint:
                raise IdempotencyKeyReused()                     # 422
            if existing.state == "started":
                raise IdempotentRequestInFlight()                # 409, only reachable with leases (below)
            return replay(existing)

        result = await run(session)                              # the effect, in the same transaction
        await session.execute(
            update(IdempotencyKey)
            .where(IdempotencyKey.account_id == account_id, IdempotencyKey.operation == operation,
                   IdempotencyKey.key == key)
            .values(state="finished", response_code=result.status, response_body=result.body)
        )
    return result.to_response()
```

Key row, effect and stored response commit together, or not at all. If the process dies mid-request the
transaction rolls back and the key is free for the retry. Map `AppError` subclasses that represent
validation failures before inserting the key, so they are not stored.

## Concurrency

With the single-transaction flow above, the second concurrent request blocks on the unique index (or the
`FOR UPDATE`) until the first commits, then replays. That is correct but holds a connection while waiting.
If requests can run long, use a lease instead: commit the `started` row first with
`locked_until = now() + interval '30 seconds'`, do the work in a second transaction, and have concurrent
twins return 409 immediately while the lease is live. A twin that finds an expired lease may take over.
Return `Retry-After` with the 409.

## When the effect includes an external call

The single transaction cannot cover a call to a payment provider or another service. Then:

1. **Pass an idempotency key downstream.** Derive it deterministically from yours
   (`f"{account_id}:{key}"` hashed) so a retry of your request sends the same key to the provider, and
   the provider deduplicates.
2. **Record progress as recovery points** (Brandur's design): `started` -> `provider_called` -> `finished`,
   each step committed before the next external action. A retry resumes from the last recovery point
   instead of starting over.
3. **Use a transactional outbox** for messages the operation must publish (REL-8), so "committed but the
   event was lost" cannot happen.
4. **Reconcile.** A background job finds keys stuck in intermediate states past their lease and completes
   or fails them by asking the provider what happened.

## Retention

Keep keys at least as long as any client will retry: SDK retry windows plus queued jobs plus a margin.
24 hours is a common floor (Stripe prunes after at least 24 hours); some payment flows keep 7 days or more.
Prune with a batched job on `created_at`, never with a TTL that can drop a key while its request is still
retrying. Document the retention period in the API reference.

## Testing it

- Same key, same body, twice in sequence: one effect (count the rows or the fake provider's calls), byte-
  identical response bodies, same status.
- Same key, different body: 422 with `idempotency_key_reused`, no second effect.
- Two concurrent requests with the same key: exactly one effect; the other replays or gets 409.
- First request fails with a validation error: nothing stored; a corrected request succeeds.
- First request dies after the effect but before responding (inject a failure after commit): the retry
  replays the stored success.
- Different accounts, same key: two independent effects.
