# API design rules: full entries

Last verified: 2026-11-29. Assumes Python 3.12+, FastAPI with Pydantic 2.11+, .NET 10 (ASP.NET Core),
oasdiff 1.x, Spectral, and the IETF drafts named below at the versions cited.

## Contents
- API-1 Contract as a reviewed, linted, diffed artifact
- API-2 Additive-only evolution; tolerant readers
- API-3 Idempotency keys on non-idempotent mutations
- API-4 RFC 9457 errors with stable codes and correct status
- API-5 Cursor pagination from day one
- API-6 ETag/If-Match; 202 plus an operation resource
- API-7 Money, time and ID representation
- API-8 Resource-oriented design and HTTP semantics
- API-9 Field behaviour and PATCH semantics
- API-10 Deprecation as a process
- API-11 Webhooks: signed, timestamped, at-least-once
- API-12 Rate limits with 429, Retry-After and limit headers
- API-13 One wire naming convention, applied in one place

---

### API-1 · MUST · Treat the contract as a reviewed artifact; lint it and diff it in CI
**Why:** When the spec is a by-product nobody reads, breaking changes ship as side effects of refactors:
a renamed Pydantic field, a narrowed enum, a status code changed by a new exception handler. A committed
spec that CI lints and diffs turns those into a failed check on the PR that caused them.

Code-first is fine if the generated spec is committed and diffed. What matters is that a human reviews
the contract change, not which file was edited first. The same holds for any machine-read declaration of
what a service offers or needs (an AsyncAPI file, an app manifest listing permissions, events and
handlers, a capability registry): it changes in the same commit as the code that needs it.

**Bad / good:**
```yaml
# Good: .github/workflows/api-contract.yml (excerpt). Generate, lint, diff against the base branch.
- run: uv run python -m app.export_openapi > openapi.json      # code-first: dump the spec
- run: git diff --exit-code openapi.json                        # committed spec must match the code
- run: npx @stoplight/spectral-cli lint openapi.json --fail-severity=warn
- run: |
    git show origin/main:openapi.json > base.json
    oasdiff breaking base.json openapi.json --fail-on ERR
```
Pin the Spectral and oasdiff versions in CI (DEP-4). Start Spectral from `spectral:oas` and add house
rules (problem+json on 4xx/5xx, pagination parameters on list operations, no float money).

**Enforced by:** Spectral; `oasdiff breaking --fail-on ERR` (or the `oasdiff/oasdiff-action`); `buf lint`
and `buf breaking` for protobuf.

**Doesn't apply when:** the endpoint is private to one deployable and called only by code in the same
repository and release. Even then, keep the spec generated so the day it gains an outside client is not a
surprise.

**Source:** Zalando RESTful API Guidelines, "API First", https://opensource.zalando.com/restful-api-guidelines/ ;
oasdiff, https://github.com/oasdiff/oasdiff ; Spectral, https://github.com/stoplightio/spectral

---

### API-2 · MUST · Evolve additively within a version; clients read tolerantly
**Why:** Removing or renaming a field, changing its type, making an optional request field required,
tightening validation, or changing a default breaks deployed clients that you do not control and cannot
upgrade. "No one uses it" is unknowable from the server side.

**Bad / good:**
```python
# Bad: rename for consistency.
class Order(WireModel):
    customer: CustomerId          # was `customer_id`

# Good: add the new field, keep the old one, deprecate it in the spec, measure, remove in a new version.
class Order(WireModel):
    customer_id: CustomerId = Field(deprecated="Use `customer.id`; removal planned for v2.")
    customer: CustomerRef
```
As a client of other APIs, ignore unknown response fields (Pydantic's default `extra="ignore"` on models
you use to read someone else's responses) and treat enums as open: map an unknown value to an explicit
`UNKNOWN` branch, never crash on it. As a server, document that enums may grow.

The full list of breaking changes is in [evolution-and-versioning.md](evolution-and-versioning.md).

**Enforced by:** `oasdiff breaking`; `buf breaking`; review.

**Doesn't apply when:** you own every client and deploy them atomically with the server (a BFF released
with its frontend). Write that down; it stops being true quietly.

**Source:** Google AIP-180 "Backwards compatibility", https://google.aip.dev/180 ; Zalando, "Compatibility",
https://opensource.zalando.com/restful-api-guidelines/ ; Hyrum's Law, https://www.hyrumslaw.com/

---

### API-3 · MUST · Accept an idempotency key on every non-idempotent mutation
**Why:** A client that times out after the server committed cannot tell success from failure. It retries,
and without a key the customer is charged twice, the email goes out twice, the transfer happens twice.
`POST` is not idempotent by definition (RFC 9110); the key makes it safe to retry.

**Bad / good:**
<!-- snippet: api-3-idempotency-header -->
```python
# Bad: "dedupe" by looking for a recent similar payment. Races, false positives, no replayed response.

# Good: the key is scoped to the caller, fingerprinted, and stored in the same transaction as the effect.
@router.post("/v1/payments", status_code=201)
async def create_payment(
    body: CreatePayment,
    principal: Principal = Depends(authenticate),
    session: AsyncSession = Depends(db_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=255),
) -> Response:
    if not idempotency_key:          # a required Header(...) would make FastAPI answer 422, not 400
        raise IdempotencyKeyRequired()                   # 400, code idempotency_key_required
    return await idempotent(
        session,
        scope=(principal.account_id, "POST /v1/payments"),
        key=idempotency_key,
        fingerprint=fingerprint(body),
        run=lambda tx: payments.create(tx, principal, body),
    )
```
Rules of the protocol: replay returns the stored status, headers and body; same key with a different payload is
`422`; same key while the first request is still running is `409`; a missing key on an endpoint that
requires one is `400`. Keep keys at least as long as clients retry; Stripe documents that v1 keys may be
pruned once they are at least 24 hours old. Storage schema, concurrency and calls to external systems are
in [idempotency.md](idempotency.md).

**Enforced by:** a test that replays a request with the same key and asserts one effect and an identical
response; review.

**Doesn't apply when:** the operation is naturally idempotent: `PUT` of a full representation to a
client-chosen ID, `DELETE`, or a create keyed by a natural unique key the client supplies (enforced by a
unique constraint, with the conflict mapped to the existing resource).

**Source:** Stripe API, "Idempotent requests", https://docs.stripe.com/api/idempotent_requests ; Brandur Leach,
"Implementing Stripe-like Idempotency Keys in Postgres", https://brandur.org/idempotency-keys ; IETF
draft-ietf-httpapi-idempotency-key-header-09 (Nov 2026, work in progress),
https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/

---

### API-4 · MUST · Return RFC 9457 problem details with a stable code and the correct status
**Why:** A 200 carrying `{"error": ...}` is treated as success by every cache, retry policy, monitor and
SDK. Free-text errors force clients to parse messages, which breaks when wording changes. One format with
a stable code per failure lets clients branch on the code and lets operators aggregate errors.

**Bad / good:**
```python
# Bad
return JSONResponse({"success": False, "message": "Card declined"}, status_code=200)

# Good: one boundary handler maps the app's error types (ERR-4) to problem+json.
@app.exception_handler(AppError)
async def problem(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        media_type="application/problem+json",
        content={
            "type": f"https://errors.example.com/{exc.code}",
            "title": exc.title,
            "status": exc.status,
            "detail": exc.detail,
            "instance": f"urn:request:{request.state.request_id}",
            "code": exc.code,
        },
    )
```
```csharp
// .NET: AddProblemDetails() gives RFC 9457 bodies for framework errors; map domain errors explicitly.
builder.Services.AddProblemDetails();
return TypedResults.Problem(
    type: "https://errors.example.com/card_declined", title: "Card declined",
    statusCode: StatusCodes.Status402PaymentRequired,
    extensions: new Dictionary<string, object?> { ["code"] = "card_declined" });
```
Status choice, validation-error shape and what must never appear in a problem body are in
[errors-rfc9457.md](errors-rfc9457.md).

**Enforced by:** Spectral house rule requiring `application/problem+json` on 4xx/5xx responses; a test per
expected failure asserting status and `code`.

**Doesn't apply when:** a protocol fixes its own error format (OAuth 2.0 token endpoint errors, gRPC
`google.rpc.Status`). Follow that protocol.

**Source:** RFC 9457 "Problem Details for HTTP APIs", https://www.rfc-editor.org/rfc/rfc9457 ; RFC 9110
§15, https://www.rfc-editor.org/rfc/rfc9110#section-15 ; Google AIP-193 "Errors", https://google.aip.dev/193

---

### API-5 · MUST · Paginate every list from day one
**Why:** An unbounded list works in development and times out (or exhausts memory) in production when one
tenant has 2 million rows. Adding pagination later is a breaking change: existing clients see the first
page and silently miss the rest. Offset pagination skips or repeats items when rows are inserted, and
deep offsets scan every skipped row.

**Bad / good:**
```python
# Bad
@router.get("/v1/invoices")
async def list_invoices(...) -> list[Invoice]:
    return await repo.all_for(tenant)

# Good: opaque cursor, coerced maximum, stable order on a unique key.
@router.get("/v1/invoices")
async def list_invoices(
    page_size: Annotated[int, Query(ge=1)] = 50,
    page_token: str | None = None,
    tenant: Tenant = Depends(current_tenant),
) -> InvoicePage:
    size = min(page_size, MAX_PAGE_SIZE)
    after = decode_cursor(page_token, expected_filter=...) if page_token else None
    rows = await repo.invoices_page(tenant, after=after, limit=size + 1)
    return InvoicePage.from_rows(rows, size)   # next_page_token is absent on the last page
```
Cursor format, keyset SQL and filter binding are in [pagination.md](pagination.md).

**Enforced by:** Spectral house rule (array-returning operations declare pagination parameters); review.

**Doesn't apply when:** the collection is bounded by construction and small (the 7 days of the week, the
fixed set of a tenant's roles capped at 20). Document the bound in the spec.

**Source:** Google AIP-158 "Pagination", https://google.aip.dev/158 ; Markus Winand, "We need tool support
for keyset pagination" (No Offset), https://use-the-index-luke.com/no-offset

---

### API-6 · SHOULD · Use ETag with If-Match against lost updates; 202 plus an operation for long work
**Why:** Two clients read version 3, both write, and the second silently overwrites the first. Optimistic
concurrency turns that into a 412 the second client can handle. Separately, requests held open for
minutes hit proxy timeouts, get retried, and start the work twice.

**Bad / good:**
```python
# Good: conditional update.
@router.patch("/v1/orders/{order_id}")
async def update_order(order_id: OrderId, patch: OrderPatch,
                       if_match: str | None = Header(default=None)) -> Response:
    if if_match is None:
        raise PreconditionRequired()          # 428
    order = await orders.update(order_id, patch, expected_version=parse_etag(if_match))  # 412 on mismatch
    return JSONResponse(to_wire(order), headers={"ETag": etag(order.version)})

# Good: long-running work returns an operation to poll.
@router.post("/v1/reports", status_code=202)
async def start_report(req: ReportRequest) -> Response:
    op = await operations.start(kind="report", params=req)
    return JSONResponse(to_wire(op), status_code=202,
                        headers={"Location": f"/v1/operations/{op.id}", "Retry-After": "5"})
```
Operation resource shape and conditional-request details are in [http-semantics.md](http-semantics.md).

**Enforced by:** tests for the 412 and 428 paths; review.

**Doesn't apply when:** updates are commutative (increment a counter with an atomic operation) or
last-writer-wins is the stated business rule; or the work reliably completes within normal request
timeouts (a few seconds).

**Source:** RFC 9110 §13 "Conditional Requests", https://www.rfc-editor.org/rfc/rfc9110#section-13 ; RFC 6585
§3 (428), https://www.rfc-editor.org/rfc/rfc6585 ; Google AIP-154 "Resource freshness validation",
https://google.aip.dev/154 ; AIP-151 "Long-running operations", https://google.aip.dev/151

---

### API-7 · MUST · Represent money, time and IDs so they survive every client
**Why:** Floats cannot represent most decimal amounts exactly, and JSON numbers are parsed as IEEE doubles
by JavaScript and many other clients, so 64-bit integer IDs above 2^53 and large amounts lose precision.
Timestamps without an offset are interpreted in whatever zone the client happens to run in.

**Bad / good:**
```json
{"amount": 19.99, "created": "2026-11-28 10:00:00", "id": 9007199254740993}
```
```json
{"amount": {"value": 1999, "currency": "EUR"}, "createTime": "2026-11-28T10:00:00Z", "id": "pay_01JDQ7Z8X3"}
```
- **Money:** integer minor units plus an ISO 4217 code (`1999`, `"EUR"`). Minor-unit exponents differ by
  currency (JPY has 0 decimals, KWD has 3); take them from ISO 4217, not a hard-coded 2. The alternative
  default is a decimal string (`"19.99"`) plus currency, which Pydantic produces for `Decimal` in JSON mode.
  Pick one per API. Internally use `Decimal` or `int`, never `float`; .NET `decimal`.
- **Time:** RFC 3339 with an offset; emit UTC with `Z`. Reject naive datetimes at the boundary (Pydantic
  `AwareDatetime`). Dates without time are `YYYY-MM-DD`. Durations carry the unit in the name
  (`timeoutSeconds`) or use ISO 8601 durations.
- **IDs:** opaque strings. A type prefix (`pay_`, `cus_`) helps humans and logs. Do not expose sequential
  database integers (enumeration, and they leak volume). UUIDv7 is a reasonable generator: `uuid.uuid7()`
  in Python 3.14+, `Guid.CreateVersion7()` in .NET 9+.
- **Booleans that may grow** become enums (`status: "active" | "suspended"`, not `isActive`).

**Enforced by:** Spectral house rule rejecting `type: number` on money fields; type checker on `float`
annotations in wire models; review.

**Doesn't apply when:** the value is a measurement where floating point is the right model (a sensor
reading, a probability, a coordinate).

**Source:** Stripe API, "Currencies" (amounts in the smallest currency unit),
https://docs.stripe.com/currencies ; RFC 3339, https://www.rfc-editor.org/rfc/rfc3339 ; RFC 8259 §6
(number interoperability), https://www.rfc-editor.org/rfc/rfc8259#section-6 ; Zalando, "Data formats",
https://opensource.zalando.com/restful-api-guidelines/

---

### API-8 · MUST · Design around resources with correct HTTP semantics
**Why:** RPC verbs in paths (`/createPayment`, `/getUserData`) and wrong method semantics break the
machinery that relies on them: caches serve stale POST results, crawlers and prefetchers trigger "GET
/deleteUser", retries of non-idempotent PUTs double effects, and clients cannot find what they created.

**Bad / good:**
```text
Bad:  POST /createPayment            -> 200 {"paymentId": 123}
      GET  /payments/123/cancel      (state change on GET)
Good: POST /v1/payments              -> 201 Created, Location: /v1/payments/pay_01JD..., body: the payment
      POST /v1/payments/pay_01JD...:cancel   (custom method, AIP-136) -> 200 with the updated payment
```
GET and HEAD are safe; PUT and DELETE are idempotent; POST and PATCH are neither unless you make them so
(API-3). Status code choices, custom methods and the 401/403/404 question are in
[http-semantics.md](http-semantics.md).

**Enforced by:** Spectral (`spectral:oas` plus house rules for verbs in paths and 201 on creates); review.

**Doesn't apply when:** the API is deliberately RPC-shaped (gRPC, JSON-RPC, a command bus over HTTP).
Then follow that style consistently and keep its own idempotency and error rules.

**Source:** RFC 9110 §9 "Methods" and §15 "Status Codes", https://www.rfc-editor.org/rfc/rfc9110 ; Google
AIP-121 "Resource-oriented design", https://google.aip.dev/121 ; AIP-136 "Custom methods",
https://google.aip.dev/136

---

### API-9 · SHOULD · Document field behaviour and define PATCH semantics
**Why:** Without stated field behaviour, clients send `id` and `createTime` on create and some servers
accept them (mass assignment, SEC-2); clients cannot tell whether omitting a field on update clears it or
leaves it alone; and `null` means three different things in three endpoints.

**Bad / good:**
```python
# Good: separate input and output models; output-only fields never appear in input.
class PaymentOut(WireModel):
    id: PaymentId                 # output only
    create_time: AwareDatetime    # output only
    amount: MoneyOut              # immutable after create
    description: str | None

class CreatePayment(WireModel):
    model_config = ConfigDict(extra="forbid")
    amount: MoneyIn
    description: str | None = None

class PaymentPatch(WireModel):    # JSON Merge Patch semantics (RFC 7396)
    model_config = ConfigDict(extra="forbid")
    description: str | None = None

async def patch_payment(payment_id: PaymentId, patch: PaymentPatch) -> PaymentOut:
    changes = patch.model_dump(exclude_unset=True)   # absent = unchanged; explicit null = clear
    ...
```
Pick one partial-update style per API: JSON Merge Patch (`application/merge-patch+json`, absent means
unchanged, `null` means remove) as the default, or an explicit field mask (AIP-134 `update_mask`) when
clients need to clear fields that cannot be null. Mark fields in the spec with `readOnly`, `required`, and
a description of immutability.

**Enforced by:** `extra="forbid"` on input models; tests that output-only fields in a request are rejected;
review.

**Doesn't apply when:** the resource is replaced wholesale with PUT and has no partial update.

**Source:** Google AIP-203 "Field behavior documentation", https://google.aip.dev/203 ; AIP-134 "Standard
methods: Update", https://google.aip.dev/134 ; RFC 7396 "JSON Merge Patch", https://www.rfc-editor.org/rfc/rfc7396

---

### API-10 · SHOULD · Deprecate through a process, with headers and telemetry
**Why:** A field or endpoint removed after a blog post and a date is removed for the clients who read the
blog. Machine-readable deprecation signals and per-client usage data let you contact the clients still
calling, and remove only when the number reaches zero or the window closes.

**Bad / good:**
```http
HTTP/1.1 200 OK
Deprecation: @1798761600
Sunset: Sat, 01 May 2027 00:00:00 GMT
Link: <https://developer.example.com/migrations/v1-payments>; rel="deprecation"
```
`Deprecation` (RFC 9745) carries a structured-field date (`@` plus Unix seconds) saying when the resource
was or will be deprecated. `Sunset` (RFC 8594) carries an HTTP-date when it may stop responding, and must
not be earlier than the deprecation date. Mark deprecated fields and operations `deprecated: true` in the
spec, log usage per client identity, and set a migration window proportionate to your clients (months
for external APIs).

**Enforced by:** review; usage dashboards per client.

**Doesn't apply when:** the API is in a declared pre-release (beta) phase whose contract allows breaking
changes with notice.

**Source:** RFC 9745 "The Deprecation HTTP Response Header Field" (Mar 2025),
https://www.rfc-editor.org/rfc/rfc9745 ; RFC 8594 "The Sunset HTTP Header Field",
https://www.rfc-editor.org/rfc/rfc8594

---

### API-11 · MUST · Sign webhooks with a timestamp; deliver at least once; consumers deduplicate
**Why:** An unsigned webhook endpoint accepts forged events from anyone who finds the URL. A signature
without a timestamp can be replayed forever. And every real delivery system retries, so receivers that
assume exactly-once process the same "payment succeeded" twice.

**Bad / good:**
<!-- snippet: api-11-webhook-verify -->
```python
# Receiving: verify before parsing, in constant time, with a tolerance window, then dedupe by event id.
def verify(secret: bytes, msg_id: str, timestamp: str, body: bytes, signatures: str) -> None:
    try:
        sent = int(timestamp)
    except ValueError:
        raise InvalidSignature("malformed timestamp") from None   # a 401, never a 500
    if abs(time.time() - sent) > TOLERANCE_SECONDS:            # e.g. 300
        raise InvalidSignature("timestamp outside tolerance")
    signed = f"{msg_id}.{timestamp}.".encode() + body
    expected = base64.b64encode(hmac.new(secret, signed, hashlib.sha256).digest())
    for entry in signatures.split():                            # several during secret rotation
        version, _, sig = entry.partition(",")
        if version == "v1" and hmac.compare_digest(expected, sig.encode()):   # bytes: no TypeError on non-ASCII
            return
    raise InvalidSignature("no matching v1 signature")

async def receive(request: Request, session: AsyncSession = Depends(db_session)) -> Response:
    body = await request.body()                                 # raw bytes, before JSON parsing
    h = request.headers
    verify(SECRET, h.get("webhook-id", ""), h.get("webhook-timestamp", ""), body, h.get("webhook-signature", ""))
    async with session.begin():                                 # one statement: the unique key decides
        await session.execute(
            insert(WebhookInbox).values(id=h["webhook-id"], body=body).on_conflict_do_nothing()
        )                                                       # a duplicate inserts nothing
    return Response(status_code=204)                            # acknowledge fast; a worker drains the inbox
```
When sending: use the Standard Webhooks shape (`webhook-id`, `webhook-timestamp`, `webhook-signature`,
HMAC-SHA256 over `id.timestamp.body`), retry with backoff over hours to days, allow several active
secrets during rotation, and do not promise ordering. Consumers that need current state should fetch the
resource rather than trusting event order.

Checking for the id and then enqueueing is a read-then-write: two concurrent deliveries both pass the check,
and a crash between the two calls loses the event. The insert with `ON CONFLICT DO NOTHING` stores the body
and claims the id in one statement.

**Enforced by:** tests for bad signature, unversioned or non-ASCII signature, malformed and stale timestamp, and
duplicate id; ruff `S` rules do not catch `==` on secrets, so review.

**Doesn't apply when:** the transport already authenticates both ends and guarantees exactly-once
semantics end to end. In practice, this almost never holds for HTTP webhooks.

**Source:** Standard Webhooks specification, https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md ;
Stripe, "Receive Stripe events in your webhook endpoint" (duplicates, ordering, 5-minute default
tolerance), https://docs.stripe.com/webhooks

---

### API-12 · SHOULD · Answer overload with 429 and Retry-After, and advertise limits
**Why:** Without a clear signal, clients retry immediately and in lockstep, turning a brief overload into an
outage. A 429 with `Retry-After` tells well-behaved clients exactly when to come back; limit headers let
them slow down before they hit the wall.

**Bad / good:**
```http
HTTP/1.1 429 Too Many Requests
Content-Type: application/problem+json
Retry-After: 30
RateLimit-Policy: "default";q=100;w=60
RateLimit: "default";a=0;w=30

{"type": "https://errors.example.com/rate_limited", "title": "Rate limit exceeded", "status": 429,
 "code": "rate_limited"}
```
`Retry-After` (RFC 9110) is the stable part; send it on 429 and on 503 during load shedding. The
`RateLimit` and `RateLimit-Policy` fields come from an IETF draft (draft-ietf-httpapi-ratelimit-headers-12,
Nov 2026) whose syntax has changed between versions; if you adopt them, pin to a draft version in your
docs. Limits are applied per authenticated identity (SEC-8), not only per IP.

**Enforced by:** a test that exceeds the limit and asserts 429 with `Retry-After`; review.

**Doesn't apply when:** limits are enforced entirely by a gateway you do not control. Then document the
gateway's behaviour in your API docs.

**Source:** RFC 6585 §4 (429), https://www.rfc-editor.org/rfc/rfc6585#section-4 ; RFC 9110 §10.2.3
(Retry-After), https://www.rfc-editor.org/rfc/rfc9110#section-10.2.3 ; IETF RateLimit header fields draft,
https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/

---

### API-13 · SHOULD · Use one wire naming convention, applied in one place
**Why:** APIs drift into a mix of `created_at`, `createdAt` and `CreatedAt` when each model sets its own
aliases, and clients have to special-case every endpoint. In Python the domain wants `snake_case`; many
API styles want `camelCase` on the wire. Doing the translation per field invites inconsistency.

**Bad / good:**
```python
# Bad: per-field aliases scattered across models.
class Order(BaseModel):
    order_id: str = Field(alias="orderId")
    created_at: datetime = Field(serialization_alias="createdAt")
    customer_ref: str            # forgot: serialises as customer_ref

# Good (one option): a single base for every wire model.
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

class WireModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,     # accept camelCase from clients
        validate_by_name=True,      # allow Order(order_id=...) in Python code
        serialize_by_alias=True,    # model_dump() emits camelCase without remembering by_alias=True
    )
```
Trade-off to know: `validate_by_name=True` means the wire also accepts `order_id`, so two spellings become
valid input and someone will depend on both (Hyrum's law). If that matters, leave it off and construct
models with aliases in code. `validate_by_name` and `serialize_by_alias` need Pydantic 2.11 or later;
FastAPI already serialises response models by alias. This is an option, not a mandate: snake_case on the
wire (Zalando's choice) with no aliasing at all is equally valid. The rule is one convention, applied in
one place.

```csharp
// .NET: System.Text.Json uses camelCase by default in ASP.NET Core; keep it, set it once if you change it.
builder.Services.ConfigureHttpJsonOptions(o => o.SerializerOptions.PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower);
```
**Enforced by:** Spectral `casing` rule on property names; review.

**Doesn't apply when:** you are matching an existing external contract whose naming is fixed.

**Source:** Pydantic, "Configuration" (`alias_generator`, `validate_by_name`, `serialize_by_alias`),
https://docs.pydantic.dev/latest/api/config/ ; Zalando, "JSON property names",
https://opensource.zalando.com/restful-api-guidelines/ ; Google JSON style (lowerCamelCase),
https://google.github.io/styleguide/jsoncstyleguide.xml
