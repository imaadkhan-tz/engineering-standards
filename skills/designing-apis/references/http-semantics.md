# HTTP semantics for API designers

Last verified: 2026-11-29. Normative source: RFC 9110 (HTTP Semantics), plus RFC 6585 for 428 and 429.

## Contents
- Method properties
- Resource names and custom methods
- Status codes: the decision table
- 400 vs 422, 401 vs 403 vs 404
- Conditional requests and ETags
- Long-running operations
- Rate-limit and overload headers
- Response headers worth setting

---

## Method properties

| Method | Safe | Idempotent | Typical use | Success codes |
|---|---|---|---|---|
| GET | yes | yes | read a resource or list | 200, 304 |
| HEAD | yes | yes | metadata only | 200, 304 |
| POST | no | no | create in a collection; custom actions | 201 + `Location`, 200, 202 |
| PUT | no | yes | full replace or create at a client-chosen URI | 200, 201, 204 |
| PATCH | no | no (unless conditional) | partial update | 200, 204 |
| DELETE | no | yes | remove | 204, 200, 202 |

Safe means the client does not request a state change: never change state on GET, because crawlers,
prefetchers, link previews and caches will issue it. Idempotent means repeating the request has the same
intended effect as sending it once, which is what lets clients and proxies retry. Idempotency is about
effect, not response: a second DELETE may return 404 or 204; pick one and document it (204 is friendlier
to retries and is a fair use of "define errors out of existence").

## Resource names and custom methods

- Collections are plural nouns; resources are addressed by ID: `/v1/customers/{customer_id}/invoices/{invoice_id}`.
- Nest only for real ownership, and no deeper than about two levels; otherwise use a top-level collection
  with a filter.
- IDs in paths are opaque strings (API-7).
- Actions that do not map to a standard method use a custom method. Default: `POST /v1/payments/{id}:cancel`
  (Google AIP-136). Alternative where tooling or proxies dislike `:` in paths: `POST /v1/payments/{id}/cancel`.
  Pick one per API. A custom method that only changes state is often better modelled as a field update
  (`PATCH status`) or a sub-resource (`POST /v1/payments/{id}/refunds` creates a refund resource you can
  later GET).

## Status codes: the decision table

| Situation | Code | Notes |
|---|---|---|
| Read succeeded | 200 | |
| Created synchronously | 201 | `Location` header with the new resource URI; body is the resource. |
| Accepted for async processing | 202 | `Location` of an operation resource; `Retry-After` hint. |
| Success, nothing to return | 204 | No body. |
| Not modified (conditional GET) | 304 | Only with `If-None-Match`/`If-Modified-Since`. |
| Malformed request (unparseable JSON, wrong types) | 400 | |
| Unauthenticated | 401 | Must include `WWW-Authenticate`. |
| Authenticated but not allowed | 403 | Or 404 when existence itself is secret (see below). |
| Resource does not exist (or caller may not know it does) | 404 | |
| Method not supported on this resource | 405 | Include `Allow`. |
| Conflict with current state (duplicate, invalid transition, idempotent request in flight) | 409 | Problem body says which. |
| Gone, permanently, and you want clients to know | 410 | After a sunset. |
| `If-Match` precondition failed | 412 | Return the current `ETag` so the client can refetch. |
| Unsupported `Content-Type` | 415 | |
| Semantically invalid (validation, business rule, idempotency key reused with a different body) | 422 | "Unprocessable Content" in RFC 9110. |
| Precondition required (`If-Match` missing where mandatory) | 428 | RFC 6585. |
| Rate limited | 429 | `Retry-After`. RFC 6585. |
| Unexpected server fault | 500 | Generic problem body plus a correlation id; never internals. |
| Dependency down, or shedding load | 503 | `Retry-After` when you can estimate. |
| Upstream timeout at a gateway | 504 | Usually set by the gateway, not your app. |

Never return 2xx with an error body. Never return 500 for a client mistake (it pages someone and invites
retries).

## 400 vs 422, 401 vs 403 vs 404

- **400 vs 422:** a common, defensible split is 400 for requests that cannot be parsed (bad JSON, wrong
  type) and 422 for well-formed requests that fail validation or business rules. FastAPI returns 422 for
  all request validation errors by default; ASP.NET Core's `[ApiController]` returns 400. Either choice is
  fine. Choose one split, document it, and apply it everywhere, including in your custom errors.
- **401 vs 403:** 401 means "who are you?" (missing, expired or invalid credentials) and invites the client
  to authenticate. 403 means "I know who you are, and no".
- **403 vs 404:** if revealing that a resource exists is itself a leak (another tenant's invoice ID), return
  404 for both "does not exist" and "exists but not yours". Apply it consistently, or the difference in
  responses becomes an oracle (SEC-1).

## Conditional requests and ETags

- Send an `ETag` on every GET of a mutable resource and on write responses that return the resource. A strong
  ETag derived from a row version (`"v42"`) or a content hash is enough. One exception: a successful `PUT`
  response must not carry a validator unless the server stored the request body unchanged (RFC 9110 §9.3.4).
  If the server normalises or adds fields, leave out `ETag` and `Last-Modified`; the client re-reads with a GET.
- Updates (`PUT`, `PATCH`, `DELETE`) accept `If-Match: "v42"`. On mismatch return 412 with the current
  representation's ETag. On a missing header where lost updates matter, return 428 rather than proceeding
  silently.
- Make the database enforce it: `UPDATE ... SET ..., version = version + 1 WHERE id = :id AND version = :v`
  and treat zero rows as 412. Checking in application code and then writing is a race (CONC-4). EF Core
  concurrency tokens (`[ConcurrencyCheck]`, or a `rowversion` column in SQL Server) do the same and raise
  `DbUpdateConcurrencyException`.
- `If-None-Match: *` on `PUT` means "create only if it does not exist": a clean, idempotent
  create-at-known-URI.
- Conditional GET (`If-None-Match`) with 304 saves bandwidth for polling clients.

## Long-running operations

When work takes longer than a normal request timeout (exports, reports, provisioning, bulk imports):

```http
POST /v1/exports HTTP/1.1
Idempotency-Key: 7f6c...

HTTP/1.1 202 Accepted
Location: /v1/operations/op_01JDQ8
Retry-After: 5
Content-Type: application/json

{"id": "op_01JDQ8", "status": "running", "createTime": "2026-11-28T10:00:00Z"}
```

```json
GET /v1/operations/op_01JDQ8  ->  200
{"id": "op_01JDQ8", "status": "succeeded", "createTime": "...", "updateTime": "...",
 "result": {"exportUrl": "/v1/exports/exp_01JDQ9"}}
```

- `status` is a closed enum (`running`, `succeeded`, `failed`, `cancelled`) documented as open to growth.
- On failure, `error` holds an RFC 9457 problem object, not a string.
- The operation is a resource with its own retention period; polling a pruned operation returns 404.
- Starting the operation takes an idempotency key (API-3); otherwise a retried POST starts two exports.
- Offer a webhook on completion for clients that should not poll, in addition to, never instead of, the
  operation resource.

## Rate-limit and overload headers

- 429 and 503 carry `Retry-After` as delay-seconds (`Retry-After: 30`) or an HTTP-date.
- The IETF `RateLimit-Policy` and `RateLimit` fields (draft-ietf-httpapi-ratelimit-headers-12, Nov 2026)
  use structured fields: `RateLimit-Policy: "default";q=100;w=60` (quota 100 per 60-second window) and
  `RateLimit: "default";a=40;w=30` (40 units available, window resets in 30 seconds). Earlier drafts and
  many vendors use `X-RateLimit-Limit`/`-Remaining`/`-Reset`; whichever you emit, document it, and expect
  the draft's syntax may change before it becomes an RFC.
- The draft also registers a `quota-exceeded` problem type; you can use it or your own stable `type` URI.

## Response headers worth setting

- `Location` on 201 and 202.
- `ETag` on mutable resources.
- `Content-Type: application/problem+json` on errors.
- `Cache-Control: no-store` on responses with personal or tenant data unless you have designed caching.
- A request or correlation id header (`X-Request-Id` or W3C `traceparent` echo) so clients can quote it in
  support tickets (OBS-2).
