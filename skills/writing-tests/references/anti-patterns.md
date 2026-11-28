# Test anti-patterns, with rewrites

Last verified: 2026-11-28. Assumes Python 3.12+ with pytest 9.x; .NET 10 with xUnit v3.

## Contents
1. Tautological test
2. Testing the mock
3. Mock-heavy test
4. Change-detector test
5. Snapshot-everything
6. Sleep-based synchronisation
7. Shared mutable fixtures
8. Assertion-free and catch-all tests
9. Special-casing the test in production code
10. One test, many behaviours
11. Weakened test

Each entry: what it looks like, why it is wrong, the rewrite. These are the patterns `test-auditor` flags.

---

## 1. Tautological test
**Looks like:** the expected value is computed by the same formula, helper or loop as the code.
```python
def test_vat():
    assert add_vat(Decimal("80.00")) == Decimal("80.00") * VAT_RATE + Decimal("80.00")
```
**Why wrong:** if `VAT_RATE` is wrong or the rounding is wrong, both sides agree. The test cannot fail for the
bug it exists to catch. (TST-3)

**Rewrite:** a literal from the spec, with the working shown.
```python
def test_vat_at_standard_rate_rounds_half_up_to_the_penny():
    assert add_vat(Decimal("80.00")) == Decimal("96.00")      # 80.00 * 1.20
    assert add_vat(Decimal("0.05")) == Decimal("0.06")        # 0.06 exactly: 0.05 * 1.2
```

## 2. Testing the mock
**Looks like:** the double is configured to return X, and the test asserts the result is X, or asserts the
double was called with the arguments the code obviously passes.
```python
repo = Mock()
repo.get.return_value = Order(id=1, status="paid")
assert OrderService(repo).get(1).status == "paid"            # the mock's answer, returned
repo.get.assert_called_once_with(1)                           # the code's call, restated
```
**Why wrong:** nothing of yours was exercised except a pass-through. It passes if `get` ignores its argument,
hits the wrong table, or forgets the tenant filter. (TST-2, TST-9)

**Rewrite:** real repository on the test database; assert what a caller observes, including the case that
matters.
```python
def test_get_order_hides_orders_from_other_tenants(db_session, order_of_tenant_a):
    service = OrderService(SqlOrderRepository(db_session), tenant=TENANT_B)
    with pytest.raises(OrderNotFound):
        service.get(order_of_tenant_a.id)
```

## 3. Mock-heavy test
**Looks like:** five patches above a test; more set-up lines for doubles than for the scenario.
```python
@patch("app.orders.service.inventory")
@patch("app.orders.service.pricing")
@patch("app.orders.service.tax")
@patch("app.orders.service.repo")
@patch("app.orders.service.events")
def test_place_order(events, repo, tax, pricing, inventory): ...
```
**Why wrong:** it encodes the current call graph. Any refactor breaks it; no real bug does. It also usually means
the unit under test is a coordinator with no logic of its own. (TST-1, TST-2)

**Rewrite:** test the use case through its entry point with real collaborators, a container database, and one
fake at the true boundary (the payment gateway, the event bus if it is shared). If the set-up is still heavy, the
design is telling you something (see `designing-modules`).

## 4. Change-detector test
**Looks like:** asserts on private methods, internal call order, the exact SQL string, log message text, or the
number of times a helper ran.
```csharp
_mapper.Verify(m => m.Map<OrderDto>(It.IsAny<Order>()), Times.Once);
```
**Why wrong:** fails on behaviour-preserving changes, so people update it reflexively, so it no longer catches
regressions. (TST-1)

**Rewrite:** assert the DTO the endpoint returns. If the exact SQL matters (a hint, a lock clause), assert the
behaviour it causes (two concurrent transactions do not both succeed), or the query plan in an integration test.

## 5. Snapshot-everything
**Looks like:** `assert response.json() == snapshot` on a 400-line payload; a `.ambr` / `.verified.txt` file
re-recorded in the same commit as the code change.

**Why wrong:** every change fails it, so it is re-recorded without being read; it pins incidental fields
(timestamps, ordering, ids) and misses the one field that matters.

**Rewrite:** assert the fields the behaviour is about; normalise or exclude volatile ones. Snapshots are fine for
small, stable, human-reviewed artefacts (a rendered email, an OpenAPI document) where a diff is the review.
```python
body = response.json()
assert body["status"] == "refunded"
assert body["refund"]["amount"] == "10.00"
```

## 6. Sleep-based synchronisation
**Looks like:** `time.sleep(2)`, `await asyncio.sleep(0.5)`, `Thread.Sleep`, `Task.Delay` before an assertion.

**Why wrong:** too short on a loaded CI runner (flaky), too long everywhere else (slow), and it hides the real
question: what signal says the work is done? (TST-5)

**Rewrite:** await the signal: an event, a future, a `TaskCompletionSource`, a queue's `join()`, the returned task.
If the system offers no signal, poll the observable condition with a deadline, and consider adding a signal to the
code under test.
```python
await asyncio.wait_for(consumer.processed.wait(), timeout=5)
```
```csharp
var done = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
handler.Completed += (_, _) => done.TrySetResult();
await done.Task.WaitAsync(TimeSpan.FromSeconds(5), TestContext.Current.CancellationToken);
```

## 7. Shared mutable fixtures
**Looks like:** a module-level list or dict mutated by tests; a session-scoped fixture returning a mutable object
tests modify; a class-level field in an xUnit class assumed to carry state between tests; rows inserted by one test
and read by another.

**Why wrong:** results depend on order and parallelism. The suite passes alone and fails under pytest-randomly or
xdist, or the reverse. (TST-5)

**Rewrite:** each test builds its own data (builders or factories with defaults, overriding only what matters to the
test); expensive immutable resources (a container, an engine) can be shared, mutable state cannot. In xUnit, a new
class instance is created per test; use `IClassFixture` only for immutable or reset-per-test resources.

## 8. Assertion-free and catch-all tests
**Looks like:** a test that calls the code and asserts nothing ("it didn't throw"); `pytest.raises(Exception)`;
`Assert.ThrowsAny<Exception>`; `assert result` (truthy) or `Assert.NotNull(result)` as the only check.

**Why wrong:** it passes for wrong answers, and for exceptions raised by bugs (a `TypeError` satisfies
`raises(Exception)`). It inflates coverage without verifying anything. (TST-7)

**Rewrite:** assert the specific value or the specific exception type, and its relevant attribute.
```python
with pytest.raises(InsufficientFunds) as exc:
    account.withdraw(Money("500.00", "GBP"))
assert exc.value.shortfall == Money("120.00", "GBP")
```
**Enforced by:** ruff `PT011` (`pytest.raises` too broad), `PT012` (`pytest.raises` block with several statements),
`PT017` (assert on an exception inside `except`), `B017` (`assertRaises(Exception)` / `pytest.raises(Exception)`).

## 9. Special-casing the test in production code
**Looks like:** `if settings.TESTING:`, `if os.getenv("PYTEST_CURRENT_TEST")`, a `_for_test` argument, a hard-coded
branch for the exact input the test uses, or `internal` members plus `InternalsVisibleTo` added only for a test.

**Why wrong:** the tested path is not the shipped path; a hard-coded result passes the test and fails every real
input. (TST-2)

**Rewrite:** inject the dependency that made the test hard (clock, gateway, config) through the constructor or the
DI container. Add a property test or a second example to catch hard-coded answers.

## 10. One test, many behaviours
**Looks like:** `test_order_flow` that creates, pays, ships, refunds and cancels, asserting along the way.

**Why wrong:** the first failure hides the rest; the name says nothing about what broke; set-up for later steps
obscures what earlier steps check. (TST-13)

**Rewrite:** one test per behaviour, each arranging its own starting state with builders. Keep one end-to-end test
of the critical journey if it earns its cost, named for the journey.

## 11. Weakened test
**Looks like:** a changed expected value, a removed assertion, `skip`/`xfail`/`[Fact(Skip = ...)]` added, an exact
match turned into `in` or `approx` with a wide tolerance, a specific exception widened, in the same diff that changes
production code.

**Why wrong:** the test was the specification; changing it to match the code inverts the relationship. (TST-8, CORE
invariant 3)

**Rewrite:** restore the test and fix the code. If the requirement changed, say who decided, and change the test in
its own commit with that reason in the message.

**Sources:** Matt Pocock, `tdd` (tautological tests),
https://github.com/mattpocock/skills/blob/main/skills/engineering/tdd/SKILL.md ; Google Testing Blog, "Change-Detector
Tests Considered Harmful", https://testing.googleblog.com/2015/01/testing-on-toilet-change-detector-tests.html ; Google
Testing Blog, "Don't Overuse Mocks", https://testing.googleblog.com/2013/05/testing-on-toilet-dont-overuse-mocks.html ;
obra/superpowers `test-driven-development` (`writing-good-tests.md`),
https://github.com/obra/superpowers/tree/main/skills/test-driven-development ; Böckeler, "The role of developer skills in
agentic coding" (verbose and redundant tests),
https://martinfowler.com/articles/exploring-gen-ai/13-role-of-developer-skills.html ; ruff rules,
https://docs.astral.sh/ruff/rules/
