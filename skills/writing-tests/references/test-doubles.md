# Test doubles: what to fake, and how

Last verified: 2026-11-28. Assumes Python 3.12+, pytest 9.x, SQLAlchemy 2.x, testcontainers-python 4.15+;
.NET 10, xUnit v3, Testcontainers for .NET 4.x, `Microsoft.AspNetCore.Mvc.Testing`.

## Contents
- The decision table
- Vocabulary, briefly
- The adapter pattern
- Writing a good fake
- Real database: Python
- Real database and HTTP pipeline: .NET
- LLM and other paid APIs
- What not to do

## The decision table

| Dependency | Example | In tests use | Why |
|---|---|---|---|
| Your own code | services, domain objects, repositories, mappers | The real thing | Doubling it tests a different program and pins structure. |
| Value objects, DTOs, models | `Money`, a Pydantic model, a record | Real instances (builders/factories) | A `MagicMock()` model accepts any attribute and hides typos. |
| Managed out-of-process | your app's own database, its own cache, its private queue | The real engine in a container | Only your app talks to it, so its behaviour is part of yours. |
| Unmanaged out-of-process | payment provider, email/SMS, third-party APIs, shared brokers, LLM APIs | A fake (or stub) of *your adapter* | You do not control it; tests must not depend on its uptime, cost or rate limits. |
| Nondeterministic in-process | clock, random, UUIDs, environment | An injected fake (`FakeClock`, seeded RNG, `FakeTimeProvider`) | Determinism (TST-5). |
| Filesystem | uploads, exports | `tmp_path` / a temp directory | Real and cheap. Fake only if the target is remote storage (then it is unmanaged). |

## Vocabulary, briefly

- **Fake**: a working, simplified implementation that honours the contract (an in-memory gateway that stores
  charges and enforces idempotency keys). The default choice for unmanaged dependencies.
- **Stub**: returns canned answers to queries. Fine for a dependency the test only reads from.
- **Mock / spy**: records calls so the test can verify them. Use only when the outgoing call is the behaviour
  (TST-9), and prefer a fake's recorded state even then.

## The adapter pattern

Wrap each unmanaged dependency in a narrow interface you own, shaped by what your code needs, not by the
vendor's SDK. Production code depends on the interface; the app's composition root wires the real adapter;
tests wire a fake.

```python
# ports.py: shaped by our needs, in our vocabulary.
class EmailSender(Protocol):
    def send(self, message: Email) -> None: ...

# adapters/ses.py: the only module that imports the vendor SDK.
class SesEmailSender:
    def __init__(self, client: "SESClient", sender: str) -> None: ...
    def send(self, message: Email) -> None:
        self._client.send_email(...)   # translation and error mapping live here

# tests/fakes.py
@dataclass
class FakeEmailSender:
    sent: list[Email] = field(default_factory=list)
    fail_next: Exception | None = None
    def send(self, message: Email) -> None:
        if self.fail_next:
            err, self.fail_next = self.fail_next, None
            raise err
        self.sent.append(message)
```

The real adapter gets a few *contract tests* against the vendor sandbox, a local emulator (LocalStack,
Azurite) or recorded responses, run in CI on a schedule or on adapter changes. Those tests are where vendor
behaviour is checked; everywhere else trusts the port.

```csharp
public interface IEmailSender { Task SendAsync(Email message, CancellationToken ct); }

public sealed class FakeEmailSender : IEmailSender
{
    public List<Email> Sent { get; } = [];
    public Task SendAsync(Email message, CancellationToken ct) { Sent.Add(message); return Task.CompletedTask; }
}
```

A one-implementation interface is justified here because it is a real seam: an I/O boundary with a second
implementation (the fake) that exists today. Do not add interfaces for your own in-process classes just to
mock them.

## Writing a good fake

- Honour the contract, including failures: idempotency, not-found, conflicts, the errors your code handles.
  A fake that never fails lets every error path go untested.
- Make failure injectable (`fail_next`, a queue of results) so error-path tests are one line.
- Keep it small and in one place (`tests/fakes.py`, `Tests/Fakes/`), shared by all tests.
- When the real adapter's behaviour changes, the fake changes in the same PR. Contract tests that run against
  both the fake and the real adapter (same test body, two fixtures) keep them honest.

## Real database: Python

```python
# conftest.py
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, Engine
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer   # 4.15+: testcontainers.postgres is deprecated

@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    with PostgresContainer("postgres:17-alpine", driver="psycopg") as pg:   # match production's major version
        eng = create_engine(pg.get_connection_url())
        run_migrations(eng)            # alembic upgrade head, not metadata.create_all()
        yield eng
        eng.dispose()

@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    # Each test runs inside an outer transaction that is rolled back; commits inside the
    # code under test become savepoints. See SQLAlchemy "Joining a Session into an External Transaction".
    with engine.connect() as conn:
        outer = conn.begin()
        session = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            outer.rollback()
```
With pytest-xdist, each worker gets its own session-scoped container (or its own database in one container),
so workers never share rows. Tests that need real commits seen by another connection (outbox relays, advisory
locks) use a fresh database per test instead of the rollback fixture.

## Real database and HTTP pipeline: .NET

```csharp
public sealed class ApiFactory : WebApplicationFactory<Program>, IAsyncLifetime
{
    private readonly PostgreSqlContainer _db = new PostgreSqlBuilder("postgres:17-alpine").Build();

    public async ValueTask InitializeAsync()
    {
        await _db.StartAsync();
        using var scope = Services.CreateScope();
        await scope.ServiceProvider.GetRequiredService<AppDbContext>().Database.MigrateAsync();  // real migrations
    }

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseSetting("ConnectionStrings:Default", _db.GetConnectionString());
        builder.ConfigureTestServices(services =>
        {
            services.RemoveAll<IPaymentGateway>();
            services.AddSingleton<IPaymentGateway, FakePaymentGateway>();   // unmanaged: faked
        });
    }

    public override async ValueTask DisposeAsync()
    {
        await base.DisposeAsync();   // stop the host first, while its database is still up
        await _db.DisposeAsync();
    }
}

public sealed class RefundTests(ApiFactory factory) : IClassFixture<ApiFactory>
{
    [Fact]
    public async Task Refund_above_captured_amount_is_rejected_with_422()
    {
        var client = factory.CreateClient();
        var response = await client.PostAsJsonAsync("/refunds", new { orderId = "o_1", amount = 60.00m },
            TestContext.Current.CancellationToken);
        Assert.Equal(HttpStatusCode.UnprocessableEntity, response.StatusCode);
    }
}
```
`Program` needs `public partial class Program { }` when it uses top-level statements. Reset data between tests
with per-test transactions, unique ids per test, or a fresh database per class; do not rely on test order.

## LLM and other paid APIs

Never call a real LLM API in the default test run: it is slow, costs money, and is nondeterministic. Put the model
behind a port (`Completer`, `Embedder`) and fake it with deterministic responses keyed by input. Run a small,
separately marked suite against the real model for prompt and contract checks, and treat its results as evals,
not pass/fail unit tests. A stub mode switch (an env var that selects the fake adapter) lets the whole service
run offline for local and CI smoke tests.

## What not to do

- Patch your own module (`@patch("app.orders.service.compute_tax")`): you are no longer testing `compute_tax`
  or its integration.
- Mock the ORM session or `DbContext` and assert `add`/`commit` calls: you test the call sequence, and the
  query, constraint and transaction bugs pass straight through.
- `MagicMock(spec=None)` anywhere: it accepts every attribute and method, so a typo in production code passes.
  If a mock is justified, use `create_autospec(Port, instance=True)` so signatures are checked.
- Add `if settings.TESTING:` or a `_clock_override` parameter to production code. Inject the dependency through the
  constructor or the DI container instead.
- Mock concrete classes (`Mock<OrderService>` with virtual members opened up for the test). Fake the interface at
  the boundary, use the real class.

**Sources:** Khorikov, *Unit Testing: Principles, Practices, and Patterns* (2020), ch. 5, 8, 10; Hynek
Schlawack, "'Don't Mock What You Don't Own' in 5 Minutes", https://hynek.me/articles/what-to-mock-in-5-mins/ ;
Google, *Software Engineering at Google*, ch. 13 "Test Doubles" (prefer real implementations, then fakes),
https://abseil.io/resources/swe-book/html/ch13.html ; SQLAlchemy 2.0, "Joining a Session into an External
Transaction (such as for test suites)", https://docs.sqlalchemy.org/en/20/orm/session_transaction.html ;
Microsoft, "Integration tests in ASP.NET Core", https://learn.microsoft.com/aspnet/core/test/integration-tests ;
Testcontainers for .NET, PostgreSQL module, https://dotnet.testcontainers.org/modules/postgres/
