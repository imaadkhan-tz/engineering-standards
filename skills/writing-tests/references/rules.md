# Testing rules: full entries

Last verified: 2026-11-28. Assumes Python 3.12+, pytest 9.x, Hypothesis 6.x, testcontainers-python 4.15+;
.NET 10, xUnit v3, Testcontainers for .NET 4.x, FsCheck 3.x.

## Contents
- TST-1 Behaviour through public interfaces
- TST-2 Mock only unmanaged out-of-process dependencies
- TST-3 Independent expected values
- TST-4 Real database in a container
- TST-5 Deterministic tests
- TST-6 Property tests
- TST-7 Coverage as a floor; mutation testing
- TST-8 Never weaken a test to get green
- TST-9 Assert outcomes, not interactions
- TST-10 Test the failure modes
- TST-11 Vertical slices
- TST-12 Use the repo's test stack
- TST-13 Name the behaviour and condition

---

### TST-1 · MUST · Test behaviour through public interfaces, so tests survive refactoring
**Why:** A test coupled to private methods, internal call order or class layout fails on every refactor
that preserves behaviour. People learn to "fix the tests" after each change, and then the suite no longer
distinguishes a refactor from a regression. Google calls these change-detector tests.

**Bad / good:**
```python
# Bad: reaches into a private helper and pins how the total is assembled.
def test_apply_discount_helper():
    svc = PricingService(repo)
    assert svc._apply_discount(Decimal("100"), Decimal("0.1")) == Decimal("90")

# Good: the public operation a caller uses, with an observable result.
def test_quote_applies_ten_percent_loyalty_discount(pricing: PricingService, gold_customer: Customer):
    quote = pricing.quote(gold_customer, sku="KB-01", qty=1)   # list price 100.00
    assert quote.total == Decimal("90.00")
```
```csharp
// Good: through the HTTP pipeline, the interface clients actually call.
var response = await client.PostAsJsonAsync("/quotes", new { customerId = gold.Id, sku = "KB-01", qty = 1 },
    TestContext.Current.CancellationToken);
var quote = await response.Content.ReadFromJsonAsync<QuoteDto>(TestContext.Current.CancellationToken);
Assert.Equal(90.00m, quote!.Total);
```
"Public" means the module's interface to its callers: the function a service exports, the HTTP route,
the message handler. It does not mean every `public` method in C#.

**Enforced by:** `test-auditor` agent; review.

**Doesn't apply when:** a private algorithm is complex enough to deserve direct tests and cannot be reached
well through the interface. Then it is a module in hiding: extract it with its own public interface and
test that.

**Source:** Google Testing Blog, "Testing on the Toilet: Change-Detector Tests Considered Harmful",
https://testing.googleblog.com/2015/01/testing-on-toilet-change-detector-tests.html ; Kent Beck, "Test
Desiderata" (behavioral, structure-insensitive), https://kentbeck.github.io/TestDesiderata/ ; Pocock, `tdd`,
https://github.com/mattpocock/skills/blob/main/skills/engineering/tdd/SKILL.md

---

### TST-2 · MUST · Mock only unmanaged out-of-process dependencies, through your own adapter
Three parts: double only what is out-of-process and not under your control; double it at an adapter you
own, not the vendor's SDK; never double the code under change; add no test-only seams to production code.

**Why:** Each double is an assumption about how the real thing behaves. Doubling your own modules tests a
program you do not ship and locks in the current call structure. Doubling a vendor SDK directly encodes
guesses about an API you do not control, and the guesses go stale silently. Your database is a *managed*
dependency (only your app talks to it), so test it for real (TST-4). Test-only branches in production code
(`if TESTING`) mean the tested path is not the shipped path.

**Bad / good:**
```python
# Bad: patches the module under change and the vendor SDK.
@patch("billing.invoices.compute_tax")                 # our own code: now untested
@patch("stripe.PaymentIntent.create")                  # vendor SDK shape guessed in the test
def test_issue_invoice(mock_create, mock_tax): ...

# Good: one port we own, a fake implementation of it, real everything else.
class PaymentGateway(Protocol):
    def charge(self, customer: CustomerId, amount: Money, idempotency_key: str) -> ChargeResult: ...

class FakePaymentGateway:                               # honours the contract, records state
    def __init__(self) -> None:
        self.charges: dict[str, ChargeResult] = {}
    def charge(self, customer, amount, idempotency_key):
        return self.charges.setdefault(idempotency_key, ChargeResult(id=f"ch_{len(self.charges)+1}", amount=amount))

def test_issuing_invoice_charges_customer_once(db_session, fake_gateway: FakePaymentGateway):
    invoices = InvoiceService(db_session, gateway=fake_gateway)
    invoices.issue(order_id=ORDER_ID)
    invoices.issue(order_id=ORDER_ID)                   # retry by caller
    assert len(fake_gateway.charges) == 1
```
The real `StripePaymentGateway` adapter gets its own small contract test against the vendor's sandbox or a
recorded response, run less often.

```csharp
// Bad: Mock<IOrderRepository> returning canned orders in a test of OrderService.
// Good: real repository on a Testcontainers database; a fake only for IPaymentGateway.
services.RemoveAll<IPaymentGateway>();
services.AddSingleton<IPaymentGateway, FakePaymentGateway>();
```

**What counts as unmanaged and out-of-process:** third-party HTTP APIs, payment and email providers, message
brokers shared with other teams, LLM APIs, the system clock and randomness (in-process, but nondeterministic,
so injected for the same reason).

**Enforced by:** `test-auditor` and `silent-failure-hunter` agents (mocks in production paths); review.

**Doesn't apply when:** a managed dependency is impractical to run in a container (a proprietary database with
no image). Then use the closest real engine available and keep a small suite against the real one in CI. Also
not for characterization tests of legacy code with no seams, where a temporary patch is the only way in; say so
and remove it when the seam exists.

**Source:** Vladimir Khorikov, *Unit Testing: Principles, Practices, and Patterns* (Manning, 2020), ch. 5 and 8
(managed vs unmanaged dependencies); Hynek Schlawack, "'Don't Mock What You Don't Own' in 5 Minutes",
https://hynek.me/articles/what-to-mock-in-5-mins/ ; Google Testing Blog, "Testing on the Toilet: Don't
Overuse Mocks", https://testing.googleblog.com/2013/05/testing-on-toilet-dont-overuse-mocks.html ; OpenClaw
`test-audit` skill (remove test-only production seams),
https://github.com/openclaw/openclaw/blob/main/.agents/skills/test-audit/SKILL.md

---

### TST-3 · MUST · Take expected values from an independent source, never from the logic under test
**Why:** An assertion that recomputes the expected value the way the code does is a tautology: if the formula
is wrong, test and code agree and the test passes. Agents produce this constantly, because the code is the
nearest source of "truth" in their context.

**Bad / good:**
```python
# Bad: the expected value is the implementation, restated.
def test_late_fee():
    invoice = make_invoice(amount=Decimal("1200.00"), days_overdue=45)
    expected = (invoice.amount * LATE_FEE_RATE * (45 - GRACE_DAYS) / 365).quantize(Decimal("0.01"))
    assert late_fee(invoice) == expected

# Good: a worked example from the spec. 1200.00 * 18% * (45 - 15) / 365 = 17.753... -> 17.75
def test_late_fee_accrues_daily_after_grace_period():
    invoice = make_invoice(amount=Decimal("1200.00"), days_overdue=45)
    assert late_fee(invoice) == Decimal("17.75")
```
Independent sources, best first: a worked example in the spec or ticket; a value computed by hand or by a
different tool (a spreadsheet, a calculator) and written as a literal with the working in a comment; a simple
reference implementation used as an oracle in a property test; a property that must hold whatever the value
(TST-6).

**Enforced by:** `test-auditor` agent; ruff `PLR0124` catches the degenerate `x == x`; review.

**Doesn't apply when:** a round-trip or metamorphic property is the check (`decode(encode(x)) == x`,
`sort(sort(xs)) == sort(xs)`). Those use the code on both sides on purpose; the property is the oracle.

**Source:** Matt Pocock, `tdd` (tautological tests; expected values from an independent source of truth),
https://github.com/mattpocock/skills/blob/main/skills/engineering/tdd/SKILL.md

---

### TST-4 · MUST · Run persistence tests against the real database engine in a container
**Why:** In-memory providers and mocked sessions hide the bugs that matter in persistence code: transactions
and isolation, unique and foreign-key constraints, cascade rules, `NULL` semantics, collation and case
sensitivity, JSON operators, `ON CONFLICT`, locking, and the SQL your ORM actually generates. Microsoft's own EF
Core docs call the in-memory provider "highly discouraged" for testing.

**Bad / good:**
```python
# Bad
engine = create_engine("sqlite://")                     # app runs on Postgres

# Good: one container per session, migrations applied, each test in a rolled-back transaction.
@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with PostgresContainer("postgres:17-alpine", driver="psycopg") as pg:
        url = pg.get_connection_url()
        run_migrations(url)                             # alembic upgrade head
        yield url
```
```csharp
// Good
private readonly PostgreSqlContainer _db = new PostgreSqlBuilder("postgres:17-alpine").Build();
public async ValueTask InitializeAsync() => await _db.StartAsync();
```
Pin the same major version as production. Apply the real migrations rather than `create_all()` /
`EnsureCreated()`, so migration bugs surface in tests. See [test-doubles.md](test-doubles.md) for fixture
layouts and the rolled-back-transaction pattern.

**Enforced by:** `data-reviewer` agent; review.

**Doesn't apply when:** the code under test is pure logic that never touches the database: test it without one.
And where no container runtime is available in CI, fix CI; do not fall back to SQLite silently.

**Source:** Microsoft, "Choosing a testing strategy" (EF Core),
https://learn.microsoft.com/ef/core/testing/choosing-a-testing-strategy ; Testcontainers for Python,
https://testcontainers-python.readthedocs.io/ ; Testcontainers for .NET, https://dotnet.testcontainers.org/ ;
Khorikov, *Unit Testing*, ch. 10 (testing the database).

---

### TST-5 · MUST · Make tests deterministic
Inject the clock and randomness; await real completion signals instead of sleeping; give each test its own
data; run in random order.

**Why:** A flaky test destroys the signal for the whole suite: people re-run until green and stop reading
failures. Google measured about 1.5% of all test runs reporting a flaky result, and nearly 16% of tests with
some flakiness. The sources are well known: wall-clock time, randomness, ordering between tests, shared
mutable state, sleeps standing in for synchronisation, and real network.

**Bad / good:**
```python
# Bad: depends on today's date and on the worker finishing within 1 second.
def test_subscription_expires():
    sub = Subscription.start(plan="monthly")            # uses datetime.now() inside
    time.sleep(1)
    assert not sub.is_expired()

# Good: the clock is a dependency; time moves when the test says so.
def test_monthly_subscription_expires_after_end_of_period():
    clock = FakeClock(datetime(2026, 1, 31, 12, 0, tzinfo=UTC))
    sub = Subscription.start(plan="monthly", clock=clock)
    clock.advance(days=29)                              # 2026-03-01: past Feb 28
    assert sub.is_expired()

# Good: await the signal, with a timeout as a safety net, not a guess.
async def test_worker_processes_job(queue, worker):
    job = await queue.put(payload)
    await asyncio.wait_for(job.done.wait(), timeout=5)
    assert job.result == "ok"
```
```csharp
var time = new FakeTimeProvider(new DateTimeOffset(2026, 1, 31, 12, 0, 0, TimeSpan.Zero));
var sub = Subscription.Start(Plan.Monthly, time);
time.Advance(TimeSpan.FromDays(29));
Assert.True(sub.IsExpired);
```
Run the suite in random order (pytest-randomly) and in parallel (pytest-xdist; xUnit runs test collections in
parallel by default), so hidden coupling shows up in your run, not in someone else's.

A flaky test you cannot fix now is quarantined with an owner and a date, not retried until green.

**Enforced by:** ruff `DTZ005` (naive `datetime.now()`), `ASYNC251` (blocking sleep in async code); xUnit analyzer
`xUnit1031` (blocking task operations in tests); BannedApiAnalyzers `RS0030` with `DateTime.Now`,
`DateTime.UtcNow` and `Thread.Sleep` in `BannedSymbols.txt`; pytest-randomly; review.

**Doesn't apply when:** the test is about real time itself (a timeout firing against a real socket). Keep those
few, mark them, and give them generous, documented bounds.

**Source:** Google Testing Blog, "Flaky Tests at Google and How We Mitigate Them",
https://testing.googleblog.com/2016/05/flaky-tests-at-google-and-how-we.html ; Microsoft,
`FakeTimeProvider`, https://learn.microsoft.com/dotnet/api/microsoft.extensions.time.testing.faketimeprovider

---

### TST-6 · SHOULD · Write property tests for invariants, round-trips and large input spaces
**Why:** Example tests check the cases you thought of. Property tests generate the ones you did not: empty,
huge, unicode, negative, boundary, duplicate. They find real bugs in parsers, serializers, money and date
arithmetic and state machines, and the shrunk counterexample is a ready-made regression test.

**Bad / good:**
```python
# Good: round-trip and an invariant, with a pinned regression example.
@given(st.builds(Order, lines=st.lists(order_lines(), max_size=50)))
@example(Order(lines=[]))                               # found by Hypothesis once; keep it
def test_order_survives_json_round_trip(order: Order):
    assert Order.model_validate_json(order.model_dump_json()) == order

@given(amount=money(), parts=st.integers(min_value=1, max_value=100))
def test_split_preserves_total_and_differs_by_at_most_one_cent(amount: Money, parts: int):
    shares = split(amount, parts)
    assert sum(shares, Money.zero(amount.currency)) == amount
    assert max(shares) - min(shares) <= Money.cent(amount.currency)
```
See [property-testing.md](property-testing.md) for patterns and FsCheck.

**Enforced by:** review.

**Doesn't apply when:** the behaviour is a fixed mapping with few cases (status code table, small enum). A
parametrized example test says it more clearly.

**Source:** Hypothesis documentation, https://hypothesis.readthedocs.io/ ; FsCheck, https://fscheck.github.io/FsCheck/ ;
Trail of Bits `property-based-testing` plugin (paraphrased), https://github.com/trailofbits/skills

---

### TST-7 · SHOULD · Treat coverage as a floor on changed lines, never a target; use mutation testing on critical modules
**Why:** Coverage measures what ran, not what was checked. A test with no assertion covers as well as a good
one, so coverage targets reward exactly the tests this skill rejects. A floor on changed lines catches untested
code; mutation testing measures whether the tests would notice a wrong line.

**Bad / good:**
```python
# Bad: runs the pricing code and checks nothing; coverage goes up, a wrong discount still passes
def test_quote() -> None:
    quote_for(cart_with(items=3))

# Good: asserts the outcome, so the mutant that changes the threshold or the rate fails it
def test_quote_applies_the_bulk_discount_from_three_items() -> None:
    assert quote_for(cart_with(items=3)).discount_rate == Decimal("0.10")
    assert quote_for(cart_with(items=2)).discount_rate == Decimal("0")
```

**How:** branch coverage (`--cov-branch`) with a diff-coverage floor (`diff-cover coverage.xml
--compare-branch=origin/main --fail-under=90`, or the repo's existing number); `mutmut` or Stryker.NET (`--since`
for changed code) on modules where a silent bug is expensive: money, auth, permissions, data migration,
pricing, scheduling. Each surviving mutant is either a missing test or dead code.

**Enforced by:** diff-cover in CI; mutmut / Stryker.NET (`thresholds.break`) on critical modules.

**Doesn't apply when:** generated code, thin wiring, or code exercised by integration tests that the coverage tool
does not see. Exclude it explicitly with a reason rather than writing hollow tests.

**Source:** Google, "State of Mutation Testing at Google" (ICSE-SEIP 2018),
https://research.google/pubs/state-of-mutation-testing-at-google/ ; mutmut, https://mutmut.readthedocs.io/ ;
Stryker.NET configuration, https://stryker-mutator.io/docs/stryker-net/configuration/

---

### TST-8 · MUST · Leave existing tests intact to get green; change one only for a stated requirement change
**Why:** An existing test is a record of behaviour someone relied on. Agents under pressure to finish edit
the expected value, loosen the assertion, add `skip`, or delete the test, and report success. Anthropic's
harness guidance calls removing or editing tests unacceptable because it can hide missing or broken
functionality; Beck lists disabling or deleting tests as a sign the agent is cheating.

**Bad / good:**
```python
# Bad: the code now returns 18.00, so the test is "updated".
-    assert late_fee(invoice) == Decimal("17.75")
+    assert late_fee(invoice) == Decimal("18.00")

# Bad: loosened until it passes.
-    with pytest.raises(InsufficientFunds):
+    with pytest.raises(Exception):

# Good: the test stays; the code is fixed. If finance really changed the rule, the hand-off says:
# "Requirement change (ticket #512): fees now round up to the next cent. Test updated in its own commit."
```
**Enforced by:** CORE.md invariant 3; `guard_tests` hook (warns, can block) on deletions, new skips and
weakened assertions; ruff `PT011` (`pytest.raises` too broad); review.

**Doesn't apply when:** the requirement changed (say so, cite who decided, change the test as a separate step);
the test is genuinely wrong (show why with evidence, fix it in its own commit); or a change-detector test is
being replaced by a behavioural one that covers the same behaviour.

**Source:** Anthropic, "Effective harnesses for long-running agents",
https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents ; Kent Beck, "Augmented coding:
beyond the vibes", https://tidyfirst.substack.com/p/augmented-coding-beyond-the-vibes

---

### TST-9 · MUST · Assert outcomes; verify an interaction only when the interaction is the contract
**Why:** `mock.assert_called_once_with(x)` after code that calls `mock(x)` restates the implementation. It
passes when the result is wrong and fails when the code is refactored to an equivalent call. For queries
(calls that return data), the result is the behaviour. For commands sent to an unmanaged system (send this
email, publish this event, charge this card), the outgoing message *is* the behaviour, and verifying it is
right.

**Bad / good:**
```python
# Bad: rate provider is a query; asserting the call adds nothing and pins the call shape.
rates.get_rate.return_value = Decimal("0.92")
convert(Money("100.00", "USD"), "EUR", rates)
rates.get_rate.assert_called_once_with("USD", "EUR")

# Good: assert the result.
rates = FakeRates({("USD", "EUR"): Decimal("0.92")})
assert convert(Money("100.00", "USD"), "EUR", rates) == Money("92.00", "EUR")

# Good: the email is the contract, so check what was sent (state of the fake, not call bookkeeping).
assert outbox.sent == [Email(to="ana@example.com", template="refund_issued", data={"amount": "10.00"})]
```
**Enforced by:** `test-auditor` agent; review.

**Doesn't apply when:** see above: outgoing commands to unmanaged dependencies. Even then, prefer asserting on a
fake's recorded state over call-count bookkeeping.

**Source:** Khorikov, *Unit Testing*, ch. 5 (communication with unmanaged dependencies is observable behaviour;
with managed ones it is an implementation detail); Martin Fowler, "Mocks Aren't Stubs",
https://martinfowler.com/articles/mocksArentStubs.html

---

### TST-10 · MUST · Test the failure modes, not only the happy path
**Why:** Agent-written suites are mostly happy paths. Incidents come from the other paths: the boundary value,
the dependency timeout, the other tenant's id, the duplicate message, the default that silently replaced an
error. Each changed unit gets a pass through the lenses.

**How:** run [failure-mode-lenses.md](failure-mode-lenses.md) over the change: boundaries, error paths,
authorization and cross-tenant access, ordering and replay, cross-boundary contracts, lifecycle, silent
degradation. For each relevant failure mode, find the existing test or write one.

**Bad / good:**
```python
# Bad: the only test is the happy path
def test_add_line(cart):
    cart.add_line(sku="KB-01", qty=1)
    assert len(cart.lines) == 1

# Good: the boundaries and the other tenant, each named
@pytest.mark.parametrize("qty", [0, -1, MAX_QTY + 1], ids=["zero", "negative", "over_max"])
def test_add_line_rejects_quantity_outside_range(cart, qty):
    with pytest.raises(InvalidQuantity):
        cart.add_line(sku="KB-01", qty=qty)

def test_get_invoice_returns_404_for_another_tenants_invoice(client_for_tenant_b, invoice_of_tenant_a):
    response = client_for_tenant_b.get(f"/invoices/{invoice_of_tenant_a.id}")
    assert response.status_code == 404                  # not 403: do not confirm it exists
```
**Enforced by:** `adversarial-tester` agent and `/standards:harden`; `test-auditor`; review.

**Doesn't apply when:** a lens has nothing to bite on (pure function: no auth, no lifecycle). Skip that lens; say
nothing.

**Source:** OWASP Top 10:2025 A01 (broken access control) and A10 (mishandling of exceptional conditions),
https://owasp.org/Top10/2025/ ; Böckeler, "Exploring generative AI" series (happy-path, verbose tests),
https://martinfowler.com/articles/exploring-gen-ai/13-role-of-developer-skills.html

---

### TST-11 · SHOULD · Work in vertical slices: one failing test, then the code that passes it
**Why:** Writing all the tests first ("horizontal slicing") tests imagined behaviour; half get rewritten once the
code exists, and none were seen red for the right reason. One test, red, minimum code, green, next: each test is a
tracer bullet that proves one step and can fail. For bug fixes this is not optional: the reproduction is the first
test (CORE invariant 2).

**How:** pick the next behaviour from the list (process step 2); write its test; run it and read the failure
(it must fail on the assertion, not on an import); write the least code that passes; run; refactor with tests
green; repeat.

**Bad / good:**
```text
Bad:  tests for all five behaviours, then all the code, then one run: everything passes the first time,
      so no test was ever seen failing.
Good: test 1 -> run: fails on the assertion -> least code -> green -> test 2 -> run: fails -> ...
```

**Enforced by:** review; VER-2 (the revert check) catches tests that were never red.

**Doesn't apply when:** pinning existing behaviour before a refactor (characterization tests pass from the start
by design), or exploratory spikes that will be thrown away. Features are test-first by judgment; bugs always.

**Source:** Matt Pocock, `tdd` (vertical slices; tracer bullets),
https://github.com/mattpocock/skills/blob/main/skills/engineering/tdd/SKILL.md ; Kent Beck, *Test-Driven
Development: By Example* (2002).

---

### TST-12 · MUST · Use the repo's existing runner, assertion, mocking and fixture libraries
**Why:** Agents import what they know best: `unittest.mock` in a pytest-mock codebase, Moq next to NSubstitute,
FluentAssertions in a Shouldly project, a new factory library beside the existing builders. Each import splits
conventions, adds a dependency (sometimes with licence terms: FluentAssertions v8 is commercial for commercial
use), and makes the next reader learn two ways. Writing the stack down in the repo's steering file (CLAUDE.md)
is the cheapest way to prevent it.

**How:** before writing, find: runner and config (`pyproject.toml [tool.pytest]`, `*.csproj` test SDK); assertion
style (plain `assert`, Shouldly, xUnit `Assert`); doubles (pytest-mock, `unittest.mock`, NSubstitute, Moq, or
hand-written fakes); fixtures and builders (`conftest.py`, factory classes, `IClassFixture`); integration approach
(Testcontainers, `WebApplicationFactory`); naming convention. Copy the nearest existing test's shape.

**Bad / good:**
```python
# Bad: the suite uses hand-written fakes as fixtures; this adds a second mocking style and patches a path
@patch("app.billing.gateway.refund")
def test_refund(refund_mock): ...

# Good: the shape of the neighbouring tests
def test_refund_above_the_captured_amount_is_rejected(fake_gateway: FakeGateway) -> None: ...
```

**Enforced by:** review; a new test dependency in a diff is a red flag.

**Doesn't apply when:** the repo has no tests yet. Then choose the defaults in
[stack-python-dotnet.md](stack-python-dotnet.md) and record them in CLAUDE.md as the test stack. Proposing a
library change is fine as its own, stated change.

**Source:** Anthropic, Claude Code best practices (CLAUDE.md holds what the code cannot say),
https://code.claude.com/docs/en/best-practices ; Xceed, Fluent Assertions FAQ (v8 licensing),
https://xceed.com/fluent-assertions-faq/

---

### TST-13 · SHOULD · Name each test for the behaviour and condition it checks; one behaviour per test
**Why:** The test name is the failure message a person reads in CI. `test_refund_2` says nothing;
`test_refund_rejected_when_amount_exceeds_captured_amount` says what broke without opening the file. One
behaviour per test keeps the name honest and the failure specific.

**Bad / good:**
```python
def test_refund(): ...                                                  # Bad
def test_refund_rejected_when_amount_exceeds_captured_amount(): ...     # Good
```
```csharp
public void Refund_Test1() { }                                          // Bad
public void Refund_is_rejected_when_amount_exceeds_captured_amount() { } // Good, or the repo's convention
```
Several asserts on one outcome are fine (status and body of one response). Several outcomes in one test are not.
Follow the repo's naming convention when it has one (`Method_State_Expected` is common in .NET).

**Enforced by:** review.

**Doesn't apply when:** parametrized cases: the function name states the behaviour and `ids=` name the cases.

**Source:** Google, *Software Engineering at Google*, ch. 12 "Unit Testing" (test behaviours, not methods; name
tests after the behaviour), https://abseil.io/resources/swe-book/html/ch12.html
