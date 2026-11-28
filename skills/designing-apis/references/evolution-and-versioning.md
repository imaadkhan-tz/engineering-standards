# Evolving an API without breaking clients

Last verified: 2026-11-28. Assumes OpenAPI 3.x with oasdiff 1.x; protobuf with buf.

## Contents
- What counts as breaking
- Additive patterns for common changes
- Tolerant readers, strict servers
- Versioning: one scheme
- Deprecation and removal
- Checking it in CI
- gRPC and protobuf notes

---

## What counts as breaking

Breaking for existing clients (needs a new version, or an agreed migration):
- Removing or renaming a field, parameter, endpoint, enum value, header or media type.
- Changing a field's type or format (`string` to `integer`, `date-time` to `date`, number to string).
- Making an optional request field required, or adding a new required request field or parameter.
- Tightening validation: a shorter `maxLength`, a narrower `pattern`, a smaller range, a new required
  header.
- Changing a default value or the meaning of an existing value.
- Changing a success status code (200 to 201), an error `type` or code, or which errors an operation can
  return for an existing condition.
- Changing ordering, pagination behaviour or the shape of an empty result (`[]` vs `null` vs absent).
- Changing authentication or the scopes an operation needs.

Usually safe, if clients read tolerantly:
- Adding an optional request field or parameter.
- Adding a response field.
- Adding an endpoint, a new resource, a new optional header.
- Adding an enum value in a response, provided the docs said enums may grow and clients map unknown
  values to a fallback. If you never said so, treat it as breaking for strict clients.
- Loosening validation (accepting more).
- Adding a new error code for a new condition, if clients were told to fall back on the status.

Observable behaviour counts even when undocumented (Hyrum's law): timing, error text people grep for,
field order in a list. Change those deliberately and announce it.

## Additive patterns for common changes

| Want to | Do instead of the breaking change |
|---|---|
| Rename a field | Add the new field, populate both, mark the old one `deprecated: true`, remove in the next major version. |
| Change a field's type | Add a new field with the new type (`amountMinor` beside `amount`). |
| Turn a boolean into three states | Add an enum field (`status`), keep the boolean derived from it while deprecated. |
| Split a resource | Add the new resource; keep the old one as a view over it until sunset. |
| Make a field required | Keep it optional in the contract, default it server-side, and measure who omits it. |
| Change an error | Keep the old code for the old condition; add a new code for the new condition. |
| Change list ordering | Add an explicit `order_by` parameter; keep the old default. |

## Tolerant readers, strict servers

Postel's "be liberal in what you accept" has a known failure: lenient implementations let malformed input
become de facto standard, which RFC 9413 ("Maintaining Robust Protocols") examines. The split that works
for HTTP APIs:

- **As a server, validate requests strictly.** Reject unknown request fields (`extra="forbid"`), wrong
  types and out-of-range values. This catches client typos immediately (`descripton` silently ignored is a
  bug report three weeks later) and blocks mass assignment (SEC-2). Strictness on input is part of the
  contract from day one, so it never becomes a breaking tightening later.
- **As a client, read responses tolerantly.** Ignore unknown response fields, accept unknown enum values
  into an explicit fallback, and do not depend on field order. Pydantic's default `extra="ignore"` does the
  first; for enums, model the field as `MyEnum | str` or map unknowns to `UNKNOWN` explicitly.
- **Document both.** "Clients must ignore unknown fields; enums may gain values; requests with unknown
  fields are rejected."

## Versioning: one scheme

Most changes should be additive and need no version. For the rest, pick one scheme per API and use it
everywhere:

- **Default: a major version in the path** (`/v1/...`). Simple to route, visible in logs, easy to run v1
  and v2 side by side. Google AIP-185 and Zalando's guidelines allow it. Bump only for breaking changes.
- **Alternative for public APIs with many long-lived integrations: dated versions** pinned per client or
  sent in a header (Stripe pins each account to a version and transforms responses through version-change
  modules; Azure uses an `api-version` query parameter). This gives fine-grained evolution, at the cost of
  maintaining transformation layers for every old version.

Avoid content negotiation on vendor media types for versioning unless your clients already use it; it is
hard to see in logs and hard to test by hand. Never version individual fields.

A new major version is a product launch: a changelog, a migration guide, both versions running, and a
sunset date for the old one.

## Deprecation and removal

1. Mark the field or operation `deprecated: true` in the spec, with a description saying what to use
   instead and when it will be removed.
2. Send `Deprecation` (RFC 9745) on responses from deprecated endpoints, a `Link` with
   `rel="deprecation"` to the migration guide, and `Sunset` (RFC 8594) once a removal date is set:

   ```http
   Deprecation: @1798761600
   Sunset: Sat, 01 May 2027 00:00:00 GMT
   Link: <https://developer.example.com/migrations/v1-payments>; rel="deprecation"
   ```
   The `Sunset` time must not be earlier than the `Deprecation` time.
3. Record usage of deprecated operations and fields per client identity, and contact the clients still
   calling.
4. Remove only when usage is zero or the announced window has closed. After removal, return 410 Gone with
   a problem body pointing to the migration guide for a period, rather than a bare 404.

For deprecated request fields, keep accepting them through the window; for deprecated response fields,
keep sending them.

## Checking it in CI

```bash
# OpenAPI: fail the build on breaking changes against the main branch.
oasdiff breaking base.json openapi.json --fail-on ERR

# Show everything that changed, for the PR description.
oasdiff changelog base.json openapi.json

# Protobuf
buf breaking --against '.git#branch=main'
```

Treat an oasdiff `ERR` as a stop: either make the change additive or get agreement for a new version
(DES-13). `WARN` level findings (for example, a newly deprecated operation) belong in the changelog.

## gRPC and protobuf notes

Optional; apply when the service exposes gRPC.

- Never reuse or renumber a field. When removing one, add `reserved` for both its number and its name so
  nobody reintroduces it with a different meaning.
- Changing a field's type is breaking even when the wire encoding happens to be compatible; generated code
  in other languages will differ.
- Add new fields as optional; proto3 `optional` gives explicit presence when "unset" must differ from the
  default value.
- First enum value is `<ENUM>_UNSPECIFIED = 0`, so an unknown or unset value is distinguishable.
- Errors use `google.rpc.Status` with an `ErrorInfo` detail carrying a stable `reason` and `domain`
  (AIP-193). Status codes map from your error classes as HTTP statuses do (`INVALID_ARGUMENT`,
  `NOT_FOUND`, `ALREADY_EXISTS`, `FAILED_PRECONDITION`, `ABORTED`, `RESOURCE_EXHAUSTED`, `UNAVAILABLE`).
- Set a deadline on every call and propagate it (REL-1); gRPC has no default deadline.
- Paginate list RPCs with `page_size` / `page_token` / `next_page_token` (AIP-158), from the first version.
- Run `buf lint` and `buf breaking` in CI.
