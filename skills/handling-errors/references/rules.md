# Error-handling rules: full entries

Last verified: 2026-11-28. Assumes Python 3.12+, .NET 10.

## Contents
- ERR-1 Catch narrowly
- ERR-2 No plausible values on failure
- ERR-3 Chain the cause
- ERR-4 Classify by retryability and fault
- ERR-5 Validate at trust boundaries
- ERR-6 Fail closed
- ERR-7 Log once, where handled
- ERR-8 Never swallow cancellation
- ERR-9 Fallbacks are stated, observable and exercised
- ERR-10 Leave state consistent

---

### ERR-1 · MUST · Catch only exceptions you can handle, at the narrowest scope
**Why:** A broad catch hides bugs (a `KeyError` from a typo gets handled as "not found") and makes the
`try` block's real failure unclear. A narrow `try` around one call says exactly which failure is expected.

**Bad / good:**
```python
# Bad: the whole function is guarded; a bug in parse_total() is reported as "payment failed".
try:
    resp = client.charge(order.id, amount)
    total = parse_total(resp)
    repo.mark_paid(order.id, total)
except Exception:
    log.warning("payment failed")

# Good: only the call that can fail for an expected reason is guarded.
try:
    resp = client.charge(order.id, amount)
except PaymentDeclined as err:
    raise OrderNotPaid(order.id, reason=err.code) from err
total = parse_total(resp)
repo.mark_paid(order.id, total)
```
```csharp
// Good: catch the specific, expected exception; let everything else reach the handler.
try { await _payments.ChargeAsync(order.Id, amount, ct); }
catch (PaymentDeclinedException ex) { throw new OrderNotPaidException(order.Id, ex.Code, ex); }
```
**Enforced by:** ruff `E722` (bare except), `BLE001` (blind except), `S110` (try-except-pass),
`TRY` rules; .NET `CA1031` (enable via `AnalysisLevel` `latest-all` or `.editorconfig`).

**Doesn't apply when:** you are at a process boundary (request middleware, job runner, `main`) whose job
is to catch everything, record it, and return a generic failure. One such handler per boundary.

**Source:** Google Python Style Guide §2.4 "Exceptions" (no catch-all, minimise `try` size), https://google.github.io/styleguide/pyguide.html#24-exceptions ;
Microsoft CA1031, https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca1031

---

### ERR-2 · MUST · Never turn a failure into a plausible value
**Why:** `return []` on a database error makes "the query failed" look exactly like "there are no rows".
Downstream code then acts on wrong data: refunds nothing, emails no one, reports zero revenue. This is
the most common silent-failure pattern in generated code, and OWASP Top 10:2025 now lists it as
A10 "Mishandling of Exceptional Conditions".

**Bad / good:**
```python
# Bad
def get_orders(customer_id: CustomerId) -> list[Order]:
    try:
        return repo.orders_for(customer_id)
    except DatabaseError:
        return []

# Good: let it propagate (the boundary returns 503), or make absence explicit in the type.
def get_orders(customer_id: CustomerId) -> list[Order]:
    return repo.orders_for(customer_id)

def find_customer(customer_id: CustomerId) -> Customer | None:  # None means "does not exist", documented.
    ...
```
```csharp
// Bad: catch { return Array.Empty<Order>(); }
// Good: let it propagate, or use TryXxx / a result type when absence is an expected outcome.
public bool TryGetCustomer(CustomerId id, [NotNullWhen(true)] out Customer? customer) { ... }
```
**Enforced by:** `scan_diff` hook flags `except ...: return None/[]/{}` and empty `catch`; `silent-failure-hunter` agent.

**Doesn't apply when:** the default is the documented, correct business answer (an optional feature flag
that defaults to off when unset), and the failure is still recorded as a metric or log.

**Source:** OWASP Top 10:2025 A10, https://owasp.org/Top10/2025/ ; Anthropic `silent-failure-hunter` agent
("fallbacks must be explicit and justified"), https://github.com/anthropics/claude-plugins-official

---

### ERR-3 · MUST · Chain the cause when translating an exception
**Why:** A translated exception without its cause loses the stack trace and the original error, which is
usually the only clue to what actually broke.

**Bad / good:**
```python
except httpx.TimeoutException:
    raise InventoryUnavailable(sku)           # Bad: cause lost
except httpx.TimeoutException as err:
    raise InventoryUnavailable(sku) from err  # Good
```
```csharp
catch (Exception ex) { throw ex; }                          // Bad: resets the stack trace (CA2200)
catch (Exception ex) { throw new X(ex.Message); }           // Bad: drops type and stack
catch (HttpRequestException ex) { throw new InventoryUnavailableException(sku, ex); } // Good
catch (Exception) { Cleanup(); throw; }                     // Good: rethrow preserves the stack
```
**Enforced by:** ruff `B904`; .NET `CA2200`.

**Doesn't apply when:** the cause contains secrets or personal data that must not cross a trust boundary.
Then log the cause internally and raise `from None` with a correlation id.

**Source:** PEP 3134 (exception chaining), https://peps.python.org/pep-3134/ ; CA2200, https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca2200

---

### ERR-4 · SHOULD · Classify expected errors by retryability and fault, in the type or code
**Why:** Callers need two answers: "should I retry?" and "is this my fault?". If that lives in message text,
every caller parses strings and breaks on rewording. Blind retries of non-retryable errors multiply
load during outages (see REL-2).

**Bad / good:**
```python
# Good: a small, closed hierarchy. Callers branch on type; middleware maps to status codes.
class AppError(Exception):
    retryable: ClassVar[bool] = False
    status: ClassVar[int] = 500

class InvalidRequest(AppError):      status = 422
class NotFound(AppError):            status = 404
class Conflict(AppError):            status = 409
class DependencyUnavailable(AppError):
    retryable = True
    status = 503
```
See [retryable-vs-fatal.md](retryable-vs-fatal.md) for the full model, HTTP and queue mapping, and .NET shape.

**Enforced by:** review.

**Doesn't apply when:** a script or one-off tool where every failure ends the process.

**Source:** AWS Builders' Library, "Timeouts, retries, and backoff with jitter" (retry only what is
transient), https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/ ; RFC 9457
problem types for machine-readable error codes, https://www.rfc-editor.org/rfc/rfc9457

---

### ERR-5 · MUST · Validate at trust boundaries into typed values; trust them inside
**Why:** Validation scattered through the core produces two failures at once: gaps where the boundary
forgot a check, and noise where internal functions re-check what the types guarantee. Parse once at the
edge into a type that cannot hold invalid data.

**Bad / good:**
```python
# Bad: every layer re-checks.
def apply_discount(order: dict, pct) -> None:
    if pct is None or not isinstance(pct, (int, float)) or pct < 0 or pct > 100: ...

# Good: the boundary parses; the core accepts only valid types.
class DiscountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    percent: Annotated[Decimal, Field(ge=0, le=100)]

def apply_discount(order: Order, percent: Percent) -> Order: ...
```
**Enforced by:** type checker in strict mode; review.

**Doesn't apply when:** an internal invariant is cheap to assert and catastrophic to violate (money, auth).
An explicit check there is defence in depth, not noise.

**Source:** Alexis King, "Parse, don't validate", https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/ ;
OWASP Input Validation Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html

---

### ERR-6 · MUST · Fail closed
**Why:** If the permission check throws and the code continues, the default outcome of an error is access.

**Bad / good:**
```python
try:
    allowed = policy.can_edit(user, doc)
except PolicyServiceError:
    allowed = True        # Bad: an outage grants access
# Good: no handling here. The boundary returns 503 and nothing is edited.
allowed = policy.can_edit(user, doc)
```
**Enforced by:** `security-reviewer` agent; negative tests (SEC-1).

**Doesn't apply when:** never for authorization. For non-security features (recommendations, a
personalised banner) degrading to a neutral default is fine if it is recorded (ERR-9).

**Source:** OWASP Top 10:2025 A10 and A01, https://owasp.org/Top10/2025/

---

### ERR-7 · SHOULD · Log an exception once, at the boundary that handles it
**Why:** Log-and-rethrow at every layer turns one failure into five log entries with partial context, and
hides which layer actually decided what to do.

**Bad / good:**
```python
# Bad: repository, service and handler each log the same exception.
# Good: inner layers add context by chaining or raising typed errors; the boundary logs once.
log.exception("request failed", route=route, order_id=order_id)  # in the boundary handler
```
**Enforced by:** review; ruff `TRY400` (use `log.exception` inside `except`) helps keep the stack.

**Doesn't apply when:** an inner layer handles and absorbs the error (a named, expected failure). It logs,
because no one else will.

**Source:** Google SRE book, "Monitoring Distributed Systems", https://sre.google/sre-book/monitoring-distributed-systems/ ;
structlog logging best practices, https://www.structlog.org/en/stable/logging-best-practices.html

---

### ERR-8 · MUST · Never swallow cancellation or interrupt signals
**Why:** In asyncio, `CancelledError` is how timeouts and shutdown work. Swallowing it makes tasks
unkillable and timeouts silently ineffective. In .NET, catching `OperationCanceledException` as a generic
failure turns a client disconnect into a 500 and keeps doing work no one wants.

**Bad / good:**
```python
try:
    await process(batch)
except BaseException:           # Bad: also catches CancelledError and KeyboardInterrupt
    log.exception("failed")

try:
    await process(batch)
except asyncio.CancelledError:
    await release(batch)
    raise                       # Good: clean up, then re-raise
```
```csharp
catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; } // let it end the request
```
**Enforced by:** ruff `BLE001` flags `except BaseException` without re-raise; review.

**Doesn't apply when:** a top-level supervisor deliberately converts cancellation into a clean shutdown.

**Source:** Python docs, "Coroutines and Tasks: Task Cancellation", https://docs.python.org/3/library/asyncio-task.html#task-cancellation ;
.NET "Cancellation in managed threads", https://learn.microsoft.com/dotnet/standard/threading/cancellation-in-managed-threads

---

### ERR-9 · SHOULD · A fallback must be stated, observable and exercised, or removed
**Why:** Fallback paths run rarely, so they are the least tested code in the system and tend to fail
exactly when needed. They also hide that the primary path is broken.

**Bad / good:**
```python
# Bad: silent, untested fallback.
try:
    rate = fx_client.rate("EUR", "USD")
except Exception:
    rate = Decimal("1.08")

# Good: stated in the contract, counted, and covered by a test that forces it.
try:
    rate = fx_client.rate("EUR", "USD")
except FxUnavailable:
    metrics.increment("fx.fallback_to_cached")
    rate = fx_cache.last_known("EUR", "USD", max_age=timedelta(hours=1))  # raises if too stale
```
**Enforced by:** `silent-failure-hunter` agent; a test that forces the fallback.

**Doesn't apply when:** n/a. If you can't make it observable and tested, fail fast instead.

**Source:** AWS Builders' Library, "Avoiding fallback in distributed systems", https://aws.amazon.com/builders-library/avoiding-fallback-in-distributed-systems/

---

### ERR-10 · MUST · Leave state consistent on failure
**Why:** An exception halfway through a multi-step write leaves half the change applied: the order is
marked paid but the ledger entry is missing.

**Bad / good:**
```python
# Good: one transaction at the use-case boundary; nothing commits unless everything succeeds.
with session.begin():
    order.mark_paid(payment_id)
    ledger.record(order.id, amount)
```
For steps that cross systems (a DB write plus a message), use a transactional outbox or make each step
idempotent so a retry completes the work (DATA-6, REL-8).

**Enforced by:** a test that injects a failure mid-operation and asserts no partial state.

**Doesn't apply when:** steps are independent and each is useful on its own.

**Source:** OWASP Top 10:2025 A10 (state left inconsistent after exceptions); Kleppmann, *Designing
Data-Intensive Applications*, ch. 7 "Transactions".
