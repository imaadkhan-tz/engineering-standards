---
name: writing-tests
description: Use when adding, changing, reviewing or deleting tests; deciding what to test or how; choosing mocks, fakes or test databases; fixing a flaky or failing test; or writing code test-first.
---

# Writing tests

A test earns its place by failing when the behaviour it protects breaks, and only then. Agent-written
tests fail this both ways: they pass while the system is broken (the expected value is recomputed the way
the code computes it, the unit under test is mocked, the assertion checks that a mock was called with what
the code passed it), and they break when nothing is wrong (they pin private structure, call order, or a
snapshot nobody reads). Write tests against the public behaviour a caller depends on, with expected values
from outside the code, using real collaborators wherever they are cheap, and prove each one can go red.

## When to use
- Writing tests for new code, a bug fix, or a refactor; reviewing a diff that adds or edits tests.
- Choosing between a mock, a fake, a container, or the real thing.
- A test is flaky, slow, or fails after a refactor that did not change behaviour.
- Deciding whether a test is worth keeping, or whether coverage is "enough".

## When not to use
- Diagnosing why an existing test fails: start with `debugging`, then come back for the regression test.
- Performance benchmarks and load tests: see `optimizing-performance`.

## Process
1. **Read the test stack.** Find the runner, assertion style, mocking library, fixtures, factories,
   integration setup and naming convention already in the repo; read two neighbouring test files. Done
   when you can name each, and your tests will use only those (TST-12).
2. **List the behaviours.** From the request or spec, write the behaviours a caller can observe: inputs to
   outputs, state changes, emitted events, errors. Then run the failure-mode lenses over the change
   ([references/failure-mode-lenses.md](references/failure-mode-lenses.md)). Done when each behaviour and
   each relevant failure mode is one line, phrased as a test name (TST-10, TST-13).
3. **Pick the seam.** Test through the public interface of the module: the function, the HTTP endpoint,
   the handler. Use real code for everything you own, the real database in a container, and a fake or
   stub only at your adapter for unmanaged out-of-process dependencies. Done when every double in the plan
   replaces something out-of-process you do not control (TST-1, TST-2, TST-4).
4. **One slice at a time.** Write one test, run it, see it fail for the right reason, write the minimum code
   to pass, run it green, then the next. For bug fixes this is mandatory: the reproduction comes first. Done
   when each test has been seen red before its implementation step went in (TST-11).
5. **Get expected values from outside the code.** Literal values from the spec, a worked example, a
   hand calculation, a reference implementation, or a property that must hold. Done when no assertion
   recomputes its expected value with the logic under test (TST-3).
6. **Make it deterministic.** Inject the clock and random source; await real completion signals; give each
   test its own data. Done when the test passes in random order, in parallel, and 20 runs in a row (TST-5).
7. **Add properties where the input space is large.** Parsers, serializers, money and date arithmetic,
   state machines. Done when invariants and round-trips have a property test, or you have stated why not
   (TST-6).
8. **Prove they bite.** Revert the production change and watch every new test fail; for critical logic,
   run mutation testing on the changed module. Done when each test has failed once against wrong code
   (TST-7; `verifying-work`, VER-2).

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- TST-8: Leave existing tests intact to get green; change one only for a stated requirement change, as its own step.
- TST-2: Mock only unmanaged out-of-process dependencies, through your own adapter; never mock the code under change; add no test-only seams to production code.
- TST-3: Take expected values from an independent source, never from the logic under test.
- TST-1: Test behaviour through public interfaces, so tests survive refactoring.
- TST-9: Assert outcomes (returns, state, emitted messages); verify an interaction only when the interaction is the contract.
- TST-10: Test the failure modes, not only the happy path: boundaries, errors, authorization, ordering, contracts, lifecycle, silent degradation.
- TST-4: Run persistence tests against the real database engine in a container, not an in-memory provider or a mocked ORM.
- TST-5: Make tests deterministic: inject clock and randomness, await real signals instead of sleeping, isolate data, run in random order.
- TST-11: Work in vertical slices: one failing test, then the code that passes it.
- TST-12: Use the repo's existing runner, assertion, mocking and fixture libraries; introduce no new ones.
- TST-6: Write property tests for invariants, round-trips and large input spaces.
- TST-7: Treat coverage as a floor on changed lines, never a target; use mutation testing on critical modules.
- TST-13: Name each test for the behaviour and condition it checks; one behaviour per test.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "Mocking the repository keeps the test a fast unit test." | It tests that your code calls a mock. The bugs live in the query, the transaction and the constraint. A containerised Postgres test takes milliseconds per test once the container is up. |
| "I'll patch this internal function so the test is isolated." | Patching your own code tests a different program from the one you ship. Isolate from slow, unmanaged I/O, not from your own modules. |
| "The expected value is just `price * qty * (1 - discount)`." | That is the implementation copied into the test. If the formula is wrong, both agree. Write the number: 17.10. |
| "Asserting the mock was called proves it works." | It proves the code passed what the code passes. Assert what a caller can observe. |
| "SQLite in memory is close enough to Postgres." | Different types, constraints, locking, transaction semantics and SQL. Microsoft calls the EF in-memory provider highly discouraged for testing. |
| "The test is flaky, a retry/sleep will settle it." | Flaky means nondeterministic. Find the variable; await the signal. A sleep is a slower flake. |
| "This test is wrong, I'll update the expected value." | Maybe. Say which requirement changed and who decided, as its own step. Otherwise the test is right and the code is wrong. |
| "100% coverage, so it's well tested." | Coverage shows lines executed, not behaviour checked. A test with no assertion covers as well as one with ten. |
| "I'll write all the tests first, then the code." | Tests written in bulk test imagined behaviour and get rewritten. One slice, red then green, keeps tests honest. |
| "Adding pytest-mock / Moq / FluentAssertions makes this easier." | Your test now differs from the other 400. Use what the repo uses; propose a change separately. |
| "A snapshot catches everything." | It catches every change, so people re-record it without reading. Assert the fields that matter. |

## Red flags
- `@patch("myapp.<module under change>...")`, `mocker.patch.object(service, "_internal")`, `Mock<OrderService>` where `OrderService` is the class under test.
- `mock.assert_called_once_with(...)` or `.Verify(...)` as the only assertion in a test of a query (something that returns data).
- `expected = calculate_total(...)`, or an expected value built with the same formula, loop or helper as the code.
- `MagicMock()` for a value object, a dataclass, a Pydantic model, or a DTO.
- `UseInMemoryDatabase`, `sqlite://` or `sqlite+aiosqlite://` in tests of code that runs on Postgres or SQL Server.
- `time.sleep`, `asyncio.sleep(n)`, `Thread.Sleep`, `Task.Delay` in a test; `datetime.now()` / `DateTime.UtcNow` in code under test with no injected clock.
- `if settings.TESTING:`, a `_for_testing` parameter, or `internal` + `InternalsVisibleTo` added only so a test can reach in.
- An edited expected value, a deleted assertion, a new `skip` / `xfail` / `[Fact(Skip = ...)]`, or `pytest.raises(Exception)` replacing a specific type, in the same diff as a code change.
- New test dependency in `pyproject.toml` or a test `.csproj`.
- Test names like `test_1`, `test_service`, `test_happy_path`, `Should_Work`.
- A test file with no failure-path test for code that raises, validates, or authorizes.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "The new tests cover the change." | Each new test failing with the production change reverted, then passing. | The tests passing. |
| "The tests are not tautological." | Expected values are literals or independent oracles; point to where each comes from. | "I checked the logic." |
| "The persistence code works." | Tests passing against the real engine (Testcontainers) with the migrations applied. | In-memory provider or mocked session passing. |
| "The test is no longer flaky." | N consecutive passes (state N, at least 20), in random order and in parallel, after removing a named source of nondeterminism. | One green run. |
| "Coverage is fine." | Diff coverage on changed lines meets the repo floor, plus a mutation score for critical modules. | A global percentage. |
| "Existing tests still pass unchanged." | The suite run plus `git diff --stat -- tests/` showing only additions, or each edit justified. | "All green." |

## References
- [references/rules.md](references/rules.md): full TST entries with Python and .NET examples. Open when applying or disputing a rule.
- [references/anti-patterns.md](references/anti-patterns.md): tautological, change-detector, mock-heavy, snapshot-everything, sleep, shared mutable fixtures, testing the mock, with rewrites. Open when reviewing tests.
- [references/test-doubles.md](references/test-doubles.md): what to fake, the adapter pattern, fakes vs stubs vs mocks, Testcontainers setup. Open at step 3.
- [references/failure-mode-lenses.md](references/failure-mode-lenses.md): the adversarial lenses for finding untested failure modes. Open at step 2, and when hardening a change.
- [references/property-testing.md](references/property-testing.md): Hypothesis and FsCheck patterns that find real bugs. Open at step 7.
- [references/stack-python-dotnet.md](references/stack-python-dotnet.md): pytest strict config, xUnit v3, WebApplicationFactory, Testcontainers, mutmut, Stryker.NET, assertion libraries. Open when setting up or extending a test project.
