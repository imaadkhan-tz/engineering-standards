# Failure-mode lenses

Last verified: 2026-11-28.

## Contents
- How to run the lenses
- 1. Boundaries
- 2. Error paths
- 3. Authorization and cross-tenant access
- 4. Ordering and replay
- 5. Cross-boundary contracts
- 6. Lifecycle
- 7. Silent degradation
- Output format

Happy-path tests come naturally; incidents come from the paths nobody wrote down. This is an adversarial
pass: for each changed unit, look at it through seven fixed lenses, list what could go wrong, check whether a
test already covers it, and write the missing ones. It is the method the `adversarial-tester` agent and
`/standards:harden` follow, and you can run it by hand at step 2 of the writing-tests process.

## How to run the lenses

1. List the changed units: functions, endpoints, handlers, migrations, consumers.
2. For each unit, go through the lenses below. Write each plausible failure mode as a would-be test name.
   Skip lenses that have nothing to bite on; do not invent failure modes to fill a table.
3. Search the tests for each one (`grep` the test names, the error type, the boundary value).
4. Classify: **covered** (a test fails if this breaks), **partial** (a test touches it but would not fail),
   **uncovered**.
5. For partial and uncovered, write the test first and run it. If it passes immediately against the current
   code, it is either already covered or a wrong test; drop or fix it. If it fails and reveals a real bug, stop
   and report the bug; do not quietly fix it inside a test-writing task.

## 1. Boundaries
Values at and just past the edges of every input and every limit.
- Empty, one, many, maximum, maximum + 1: strings, lists, pages, batch sizes, file sizes.
- Zero, negative, and the largest value of the type; `Decimal` precision and rounding at half-cent.
- Dates: month end, leap day, DST transitions, timezone of the server vs the user, year boundaries, epoch.
- Unicode: combining characters, right-to-left text, emoji in names, case folding, normalisation (NFC/NFD).
- Pagination: the last page, an empty page, a cursor past the end, a page size of 0 or above the cap.

## 2. Error paths
Every way each dependency call can fail, and what the unit does then.
- Timeout, connection refused, 5xx, 429 with `Retry-After`, malformed response, partial response.
- Not found, conflict, constraint violation, deadlock, serialisation failure on retry.
- Validation failure at the boundary: wrong type, missing field, extra field, oversized payload.
- The handled error: is the right type raised or the right status returned, and is the cause kept?
- State after the failure: no partial write, no half-sent message, locks released (see `handling-errors`, ERR-10).

## 3. Authorization and cross-tenant access
Can the wrong caller reach this?
- Unauthenticated request; expired or malformed token.
- Authenticated user without the role or permission.
- **Another tenant's or another user's object id** in the path, query, body or a nested reference. Expect 404
  (not 403, which confirms existence) unless the API's documented convention differs.
- Bulk and list endpoints: does the filter apply to every row, including joins and includes?
- Background jobs and consumers: do they carry and enforce the tenant from the message, not a global default?

## 4. Ordering and replay
What happens when events arrive twice, late, out of order, or concurrently?
- The same request or message delivered twice: is the effect applied once (idempotency key, unique constraint)?
- Two concurrent requests for the same resource: lost update, double spend, duplicate row?
- Messages out of order: an "updated" before "created"; a cancel before the order it cancels.
- Retries after a timeout where the first attempt actually succeeded.
- A webhook replayed with an old timestamp or a reused signature.

## 5. Cross-boundary contracts
Where your code meets another service, another team's schema, or a stored format.
- Response and event schemas: required fields present, types as documented, enum values the consumer knows.
- Unknown fields and new enum values from a newer producer: ignored safely or rejected loudly, as designed.
- Wire format details: camelCase vs snake_case, decimal as string vs number, timestamps with offsets, null vs absent.
- Data written by the old version and read by the new one (and the reverse, during a rolling deploy).
- The fake used in tests still matches the real adapter (a contract test runs both).

## 6. Lifecycle
Start, stop, and everything that has a beginning and an end.
- Startup with a dependency down; config missing or invalid (fail fast at startup, not on first request).
- Graceful shutdown: in-flight requests finish, consumers stop pulling, work is not lost or done twice.
- Cancellation: a cancelled request stops its downstream work and releases resources (`CancelledError`,
  `OperationCanceledException` propagate).
- Resources: connections, files and locks released on every path, including errors.
- Migrations: up on real data, down if supported, and the app running against both schema versions mid-deploy.
- Expiry: tokens, caches, soft deletes, retention windows, scheduled jobs at their boundary times.

## 7. Silent degradation
Places where a failure turns into a plausible value instead of an error (see `handling-errors`, ERR-2, ERR-9).
- `except ...: return None / [] / {} / 0`, `catch { return default; }`, `?? default`, `or {}`, `.get(key, default)` on
  data that must exist.
- A fallback path (cache, default config, a "safe" value): is it reachable in a test, observable in metrics, and
  correct?
- Feature flags and config defaults when the source is unavailable.
- Truncation: lists capped without saying so, strings cut, numbers clamped.
- Logged-and-continued errors: does the caller find out?

For each, the test forces the failure and asserts it is visible: an exception, an error status, an error field, or
at minimum a metric and a log entry that a test can observe.

## Output format

When reporting gaps (for a review or a `/standards:harden` run), one row per failure mode:

| Unit | Lens | Failure mode | Status | Proposed test | Location |
|---|---|---|---|---|---|
| `POST /refunds` | Ordering and replay | Same idempotency key sent twice creates two refunds | uncovered | `test_refund_with_repeated_idempotency_key_is_applied_once` | `src/refunds/api.py:48` |
| `RefundService.create` | Silent degradation | Provider timeout returns `status="pending"` with no retry scheduled | partial | `test_provider_timeout_schedules_retry_and_increments_metric` | `src/refunds/service.py:112` |

Zero gaps is a valid result. Report only failure modes that are plausible for this code, each with the line that
makes it plausible.

**Sources:** OWASP Top 10:2025, A01 Broken Access Control and A10 Mishandling of Exceptional Conditions,
https://owasp.org/Top10/2025/ ; OWASP API Security Top 10 2023, API1 Broken Object Level Authorization,
https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/ ; Michael Nygard, *Release
It!* (2nd ed., 2018), stability anti-patterns.
