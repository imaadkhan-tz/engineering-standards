# Pagination

Last verified: 2026-11-28. Assumes PostgreSQL and SQLAlchemy 2.x for the query examples.

## Contents
- The contract
- Cursor contents and encoding
- The keyset query
- Page size
- Filters, sorting and totals
- Common mistakes

---

## The contract

Request: `page_size` (or `limit`) and `page_token` (or `cursor`). Response: the items plus
`next_page_token`, absent or empty on the last page. Google AIP-158 is the reference:

- Every list operation is paginated from its first release, because adding pagination later is a
  breaking change.
- Page tokens are opaque, URL-safe, and not user-parseable.
- A `page_size` above the maximum is coerced down to the maximum, not rejected.
- The client keeps every other parameter the same while paging; if a filter changes, reject the token
  with an invalid-argument error (400/422 with a stable code). A changed `page_size` is honoured.
- A page may hold fewer items than requested even when more pages follow. Clients loop until the token is
  absent, never until a short page.
- `total_size` is optional; most APIs should not offer it (see below).

```json
{
  "items": [ ... ],
  "nextPageToken": "eyJrIjpbIjIwMjYtMTEtMjhUMTA6MDA6MDBaIiwiaW52XzAxSkQiXSwiZiI6ImE3YzMifQ"
}
```

A `Link: <...>; rel="next"` header (RFC 8288) is a fine addition for clients that follow links, but keep
the token in the body too: many clients never read headers.

## Cursor contents and encoding

The cursor holds what the server needs to resume: the sort key values of the last item returned, and a
fingerprint of the filter it was issued for.

```python
import base64
import hashlib
import hmac
import json

def _filter_fp(filters: Mapping[str, object]) -> str:
    return hashlib.sha256(json.dumps(filters, sort_keys=True, default=str).encode()).hexdigest()[:16]

def encode_cursor(last: Invoice, filters: Mapping[str, object]) -> str:
    payload = json.dumps({"k": [last.issued_at.isoformat(), last.id], "f": _filter_fp(filters)}).encode()
    sig = hmac.new(CURSOR_KEY, payload, hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(payload + sig).decode().rstrip("=")

def decode_cursor(token: str, filters: Mapping[str, object]) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        payload, sig = raw[:-16], raw[-16:]
    except ValueError as err:
        raise InvalidPageToken() from err
    if not hmac.compare_digest(sig, hmac.new(CURSOR_KEY, payload, hashlib.sha256).digest()[:16]):
        raise InvalidPageToken()
    data = json.loads(payload)
    if data["f"] != _filter_fp(filters):
        raise InvalidPageToken("filters changed while paging")
    issued_at, inv_id = data["k"]
    return datetime.fromisoformat(issued_at), inv_id
```

Signing is optional but cheap. It stops clients from crafting cursors (and then depending on the format,
which would make it a contract under Hyrum's law), and it stops a cursor from carrying values the query
would otherwise not accept. Tenant scoping still comes from the authenticated caller, never from the
cursor.

## The keyset query

Order by the sort column plus a unique tie-breaker, and seek past the last row instead of using `OFFSET`.

```python
stmt = (
    select(Invoice)
    .where(Invoice.tenant_id == tenant.id)
    .order_by(Invoice.issued_at.desc(), Invoice.id.desc())
    .limit(size + 1)                      # one extra row tells us whether a next page exists
)
if after is not None:
    issued_at, inv_id = after
    stmt = stmt.where(tuple_(Invoice.issued_at, Invoice.id) < tuple_(issued_at, inv_id))

rows = (await session.scalars(stmt)).all()
items, has_more = rows[:size], len(rows) > size
next_token = encode_cursor(items[-1], filters) if has_more else None
```

Back it with a matching index: `CREATE INDEX ... ON invoices (tenant_id, issued_at DESC, id DESC)`.
Verify with `EXPLAIN (ANALYZE, BUFFERS)` that the query uses it (DATA-5). Postgres supports the row-value
comparison directly; on databases that do not, expand it to
`issued_at < :t OR (issued_at = :t AND id < :id)`.

EF Core: the same pattern with `.Where(i => i.IssuedAt < t || (i.IssuedAt == t && i.Id.CompareTo(id) < 0))`
and `.OrderByDescending(i => i.IssuedAt).ThenByDescending(i => i.Id).Take(size + 1)`.

## Page size

- Default around 20 to 100; maximum around 100 to 1000, set by payload size and query cost, not by guess.
- Coerce above-maximum values to the maximum and reject values below 1.
- Document both in the spec (`minimum`, `maximum`, `default` on the parameter).
- Every list endpoint has a maximum, including internal ones and exports. A bulk export that needs
  everything is a long-running operation (202 plus a file), not a page size of 1,000,000.

## Filters, sorting and totals

- **Filters** are a constrained grammar you parse into typed values (`status=paid&issued_after=...`, or an
  AIP-160 filter expression), never a string passed to SQL or to an ORM's dynamic filter builder.
- **Sorting** offers a short allow-list of orderings, each with an index and a unique tie-breaker. Every
  allowed sort needs its own cursor shape; the cursor records which sort it belongs to.
- **Totals** (`total_size`) need a `COUNT(*)` over the whole filter on every page. On large tables that
  costs more than the page itself, and the number is stale by the time the client reads it. Offer it only
  when the product needs it, and consider an estimate (`has_more`, or "1,000+").

## Common mistakes

- Paging with `OFFSET` over a table that receives inserts: items shift between pages, so clients see
  duplicates and miss rows.
- Sorting by a non-unique column (`created_at`) without a tie-breaker: rows with equal timestamps are
  returned in an unstable order and fall between pages.
- Returning a cursor that is a raw database ID or offset: clients start constructing them, and you can
  never change the sort or the storage.
- Treating a short page as the end of the list.
- Applying the page size after loading everything into memory (`rows[:size]` on an unbounded query).
- Forgetting the tenant filter in the paged query while having it in the count query, or the reverse.
