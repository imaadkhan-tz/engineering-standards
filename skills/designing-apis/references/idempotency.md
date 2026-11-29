# Idempotency keys

Last verified: 2026-11-29. Sources: Stripe API "Idempotent requests"; Brandur Leach, "Implementing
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
   - same fingerprint, first request finished: return the stored status code, headers and body;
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
and retry with the same key. When the effect includes an external call, a stored 500 is replayed rather than
re-executed, because the server cannot know whether the provider acted before the failure. When the effect
lives entirely in your database, the single-transaction flow below stores nothing on an exception: the effect
and the key roll back together, so re-executing the retry is correct and there is no 500 to replay.

## Storage

```sql
CREATE TABLE idempotency_keys (
    account_id       text        NOT NULL,
    operation        text        NOT NULL,        -- e.g. 'POST /v1/payments'
    key              text        NOT NULL CHECK (length(key) BETWEEN 1 AND 255),
    fingerprint      bytea       NOT NULL,
    state            text        NOT NULL CHECK (state IN ('started', 'finished')),
    lease_token      uuid,                         -- lease flow only: which worker owns the request
    locked_until     timestamptz,                  -- lease flow only: when that ownership expires
    response_code    int,
    response_headers jsonb,                        -- allow-listed: Content-Type, Location, ETag
    response_body    bytea,                        -- the exact bytes sent, so a replay is byte-identical
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (account_id, operation, key)
);
CREATE INDEX ON idempotency_keys (created_at);  -- for the retention job
```

The unique primary key is what makes this correct under concurrency. A read-then-insert in application
code is a race. Store the body as bytes, not `jsonb`: `jsonb` reorders keys and drops whitespace, so the
replay would differ from the original. Store the headers a client acts on (a 201's `Location`, the `ETag`,
`Content-Type` such as `application/problem+json`), and never per-request ones (`Date`, `Set-Cookie`, request
or trace ids).

## The request flow

For an effect that lives entirely in your database:

```python
from sqlalchemy.dialects.postgresql import insert  # for on_conflict_do_nothing

REPLAYED_HEADERS = ("content-type", "location", "etag")

async def idempotent(session: AsyncSession, scope: tuple[str, str], key: str, fingerprint: bytes,
                     run: Callable[[AsyncSession], Awaitable[Response]]) -> Response:
    account_id, operation = scope
    async with session.begin():                                  # READ COMMITTED (the Postgres default)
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
            if existing is None:                                 # pruned between the two statements
                raise IdempotentRequestInFlight()                # 409; the client's retry starts afresh
            if existing.fingerprint != fingerprint:
                raise IdempotencyKeyReused()                     # 422
            if existing.state == "started":
                raise IdempotentRequestInFlight()                # 409, only reachable with leases (below)
            return replay(existing)

        response = await run(session)                            # the effect, in the same transaction
        await session.execute(
            update(IdempotencyKey)
            .where(IdempotencyKey.account_id == account_id, IdempotencyKey.operation == operation,
                   IdempotencyKey.key == key)
            .values(state="finished", response_code=response.status_code,
                    response_headers={k: v for k, v in response.headers.items() if k in REPLAYED_HEADERS},
                    response_body=response.body)                 # bytes, exactly as sent
        )
    return response

def replay(row: IdempotencyKey) -> Response:
    return Response(content=row.response_body, status_code=row.response_code,
                    headers=row.response_headers)
```

Key row, effect and stored response commit together, or not at all. If the process dies mid-request the
transaction rolls back and the key is free for the retry. `run` returns a fully rendered response (a
streaming body can't be stored this way). Map `AppError` subclasses that represent validation failures
before inserting the key, so they are not stored. Under Repeatable Read the `ON CONFLICT` against a twin
that commits later raises a serialization failure instead, so run this flow at Read Committed.

## Concurrency

With the single-transaction flow above, the second concurrent request blocks on the unique index (or the
`FOR UPDATE`) until the first commits, then replays. That is correct but holds a connection while waiting.
If requests run long or call other systems, use a lease instead. A lease alone is not enough: a worker that
stalls past its lease and then resumes must not commit its result over the worker that took over. Give each
owner a token and check it where the effect commits (a fencing token):

```sql
-- 1. Claim, in its own transaction, committed before any work starts.
INSERT INTO idempotency_keys (account_id, operation, key, fingerprint, state, lease_token, locked_until)
VALUES (:account, :op, :key, :fp, 'started', :mine, now() + interval '30 seconds')
ON CONFLICT DO NOTHING RETURNING key;
-- On conflict, read the row: finished -> replay; started with a live lease -> 409 with Retry-After;
-- started with an expired lease -> take it over. No row back means someone else holds or finished it.
UPDATE idempotency_keys SET lease_token = :mine, locked_until = now() + interval '30 seconds'
WHERE (account_id, operation, key) = (:account, :op, :key) AND state = 'started' AND locked_until < now()
RETURNING key;

-- 2. Finish, in the transaction that commits the local effect. Lock the row as its owner first:
SELECT 1 FROM idempotency_keys
WHERE (account_id, operation, key) = (:account, :op, :key) AND lease_token = :mine
FOR UPDATE;                                    -- no row: the lease was taken over; roll back and stop
-- ... the local effect ...
UPDATE idempotency_keys SET state = 'finished', lease_token = NULL, locked_until = NULL,
       response_code = :code, response_headers = :headers, response_body = :body
WHERE (account_id, operation, key) = (:account, :op, :key) AND lease_token = :mine;
```

While the owner holds that row lock, a takeover waits, re-reads the row when the owner commits, finds it
`finished`, and replays. A takeover that commits first leaves the stale owner's `SELECT ... FOR UPDATE` with
no row. The token can't stop a call the stale owner already made to another system; the downstream key
(below) covers that.

## When the effect includes an external call

The single transaction cannot cover a call to a payment provider or another service. Then:

1. **Pass an idempotency key downstream.** Derive it deterministically from the whole scope of yours, so
   a retry of your request sends the same key to the provider and the provider deduplicates, while two
   operations that happen to share a client key never collide there:

<!-- snippet: api-3-downstream-key -->
```python
def downstream_key(account_id: str, operation: str, key: str, step: str = "") -> str:
    # JSON encoding keeps the parts unambiguous ("a:b" + "c" never equals "a" + "b:c").
    material = json.dumps([account_id, operation, key, step], separators=(",", ":")).encode()
    return hashlib.sha256(material).hexdigest()
```
   Pass a distinct `step` when one operation makes several downstream calls (`"charge"`, `"refund"`), so
   each call has its own key.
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
  identical response bodies, same status, and the same `Location`, `ETag` and `Content-Type`.
- Same key, different body: 422 with `idempotency_key_reused`, no second effect.
- Two concurrent requests with the same key: exactly one effect; the other replays or gets 409.
- First request fails with a validation error: nothing stored; a corrected request succeeds.
- First request dies after the effect but before responding (inject a failure after commit): the retry
  replays the stored success.
- Lease flow: a worker whose lease was taken over finishes late; its finishing transaction commits nothing.
- Different accounts, same key: two independent effects.
