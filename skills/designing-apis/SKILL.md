---
name: designing-apis
description: Use when adding or changing an HTTP or gRPC endpoint, an OpenAPI or protobuf contract, request or response models, status codes, error bodies, pagination, idempotency, versioning or deprecation, webhooks, or rate-limit behaviour, and when reviewing an API change.
---

# Designing APIs

An API is a promise to people you cannot see and code you cannot change. Once a client depends on a
field, a status code or an ordering, changing it is a migration across someone else's codebase. So the
contract is designed and reviewed as an artifact, failures are machine-readable, retries are safe, lists
are bounded, and evolution is additive. Generated endpoints tend to get the happy path right and the
contract wrong: `200 {"error": ...}`, float money, an unbounded list, a `POST` that charges twice on
retry, a field renamed "for consistency". Each is cheap to avoid on day one and expensive forever after.

## When to use
- Adding an endpoint, a resource, a field, a query parameter or a status code.
- Writing or editing an OpenAPI document, protobuf file, or request/response model.
- Mapping exceptions to HTTP responses; designing error codes.
- Any list endpoint; any non-idempotent mutation (create, charge, send, transfer).
- Renaming, removing or retyping anything a client can see; versioning or deprecating.
- Sending or receiving webhooks; adding rate limits or quotas.

## When not to use
- Internal module interfaces with no network boundary: open `designing-modules`.
- Authentication, authorization and input-handling threats: open `securing-boundaries` (SEC-1, SEC-2, SEC-8).
- Client-side retry and timeout policy: open `building-reliable-services` (REL-1, REL-2).
- Exception class design inside the service: open `handling-errors` (ERR-4 maps onto API-4 here).

## Process
1. **Find the contract and its conventions.** Locate the OpenAPI or protobuf source, the error format,
   the pagination style, the naming convention and the versioning scheme already in use. Done when you
   can name each, or the user has agreed the defaults in this skill for a new API.
2. **Model resources and methods first.** Write the resource names, methods, status codes and field
   behaviour (required, optional, output-only, immutable) in the spec before handlers. Done when every
   operation has its success code, its error codes, and its idempotency story written down (API-8, API-9).
3. **Make failure and retry explicit.** Add RFC 9457 problem responses with stable codes for each
   expected failure; add an `Idempotency-Key` to every non-idempotent mutation; add `ETag`/`If-Match` to
   updates where lost updates matter. Done when a client can decide to retry from the response alone
   (API-3, API-4, API-6).
4. **Bound every list.** Cursor pagination with a server-enforced maximum and a stable sort, from the
   first version. Done when no endpoint can return an unbounded collection (API-5).
5. **Check compatibility mechanically.** Lint the spec and diff it against the main branch. Done when
   Spectral is clean and `oasdiff breaking` (or `buf breaking`) reports no breaking changes, or each one
   is agreed and versioned (API-1, API-2).
6. **Exercise it for real.** Call the endpoint: success, each error, a replayed idempotent request, the
   last page. Done when the responses match the spec, shown with the requests and outputs.

## Rules
Ordered by impact. Full entries, with examples and exceptions, are in [references/rules.md](references/rules.md).

- API-2: Evolve additively within a version; never remove, rename, retype or tighten anything clients see. Clients read tolerantly.
- API-3: Accept an idempotency key on every non-idempotent mutation; store it atomically with the effect and replay the stored response.
- API-4: Return RFC 9457 problem details with a stable machine-readable code and the correct status; never a 2xx carrying an error.
- API-7: Represent money as integer minor units or a decimal string with a currency, never a float; timestamps as RFC 3339 UTC; IDs as opaque strings.
- API-5: Paginate every list from day one with an opaque cursor, a server-enforced maximum page size and a stable order.
- API-1: Treat the OpenAPI or protobuf contract as a reviewed artifact; lint it and diff it for breaking changes in CI.
- API-8: Design around resources with correct HTTP semantics: 201 with `Location` for creates, safe GETs, idempotent PUT and DELETE.
- API-6: Use `ETag` with `If-Match` to prevent lost updates; return 202 and an operation resource for long-running work.
- API-9: Document field behaviour (required, optional, output-only, immutable) and define PATCH semantics, including what null means.
- API-10: Deprecate through a process: `Deprecation` and `Sunset` headers, a documented migration window, per-client usage telemetry.
- API-11: Sign webhooks with a timestamp, deliver at least once with a stable event id, and design consumers to deduplicate.
- API-12: Answer overload with 429 and `Retry-After`, and advertise limits in headers clients can act on.
- API-13: Use one wire naming convention for the whole API, applied in one place (in Python, one alias-generating base model).

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "Nobody uses that field, so renaming it is fine." | You cannot see every client. Hyrum's law says somebody does. Add the new field, deprecate the old one, measure usage, then remove. |
| "We'll add pagination when the list gets big." | Adding pagination to an existing list is a breaking change (AIP-158): old clients silently get only the first page. |
| "Clients won't retry a POST." | Mobile networks, load balancers, SDKs and job runners all retry. Without a key, a timeout after commit charges twice. |
| "A float is fine for prices." | `0.1 + 0.2 != 0.3`, and JSON parsers in other languages round differently. Money drifts by cents and reconciliation fails. |
| "200 with `success: false` is simpler for the frontend." | Every proxy, cache, monitor, retry policy and SDK reads the status code. They will all treat the failure as success. |
| "The error message explains what went wrong." | Clients that branch on message text break when someone fixes a typo. The stable code is the contract; the message is for humans. |
| "It's an internal API, so contract rules don't apply." | Internal clients are deployed on their own schedule too. Breaking them breaks production just as well, and nobody gets a changelog. |
| "We'll version it as v2 if we need to change it." | A new version doubles maintenance and every client must migrate. Most changes can be additive; save versions for the rest. |
| "Offset pagination is easier." | Offsets skip and duplicate rows as data changes, and `OFFSET 100000` scans 100,000 rows. Cursors are a few more lines once. |

## Red flags
- `return {"error": ...}` or `{"success": false}` with status 200; `except Exception: return JSONResponse(..., status_code=200)`.
- `amount: float`, `price: float`, `decimal` serialised as a JSON number, `Money` without a currency.
- A list endpoint without `limit`/`page_size`, or with `OFFSET` on a large or mutating table.
- `POST` that creates or charges with no `Idempotency-Key` handling, or a key cache with no request fingerprint.
- An idempotency store that keeps the body as `jsonb` or drops `Location`/`ETag`, or a lease with no owner token checked at commit.
- A create returning `200` with no `Location` header.
- A diff that removes, renames or changes the type of a response field, adds a required request field, or tightens validation.
- A timestamp without an offset (`2026-11-28T10:00:00`), epoch numbers with no unit in the name, or sequential integer IDs in public URLs.
- An ORM entity returned directly as the response model.
- Webhook verification comparing signatures with `==`, stripping the `v1,` prefix without checking it, or no timestamp check.
- A webhook receiver that checks "seen?" and then enqueues, instead of one insert on the event id.
- Error responses containing stack traces, SQL, or internal hostnames.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "This change is backward compatible." | `oasdiff breaking main.yaml branch.yaml --fail-on ERR` (or `buf breaking`) output. | "I only added things." |
| "Retries are safe." | A test sending the same request twice with one key: one effect, identical responses; and a test with the same key and a different body getting 422. | "The handler checks for duplicates." |
| "Errors follow RFC 9457." | A captured error response showing `Content-Type: application/problem+json`, `type`, `status`, and the stable code. | The exception handler exists. |
| "The list is bounded." | A request with `page_size` above the maximum returning the maximum, and a walk to the last page. | A default limit in the query. |
| "The spec matches the code." | The spec is generated from or tested against the running app in CI, and the diff is clean. | A hand-edited YAML file nobody checks. |

## References
- [references/rules.md](references/rules.md): full rule entries with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/http-semantics.md](references/http-semantics.md): methods, status codes, conditional requests, long-running operations, rate-limit headers, custom methods. Open when choosing a method, status code or header.
- [references/errors-rfc9457.md](references/errors-rfc9457.md): problem details shape, stable codes, validation errors, FastAPI and ASP.NET Core wiring. Open when designing error responses.
- [references/pagination.md](references/pagination.md): cursor design, keyset queries, page-size limits, filtering. Open for any list endpoint.
- [references/idempotency.md](references/idempotency.md): the idempotency-key protocol, storage schema, concurrency, external side effects. Open for any create, charge, send or transfer.
- [references/evolution-and-versioning.md](references/evolution-and-versioning.md): what counts as breaking, tolerant readers, versioning schemes, deprecation headers, gRPC notes. Open when changing an existing contract.
