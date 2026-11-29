# .NET testing

Last verified: 2026-11-28. Assumes xunit.v3 4.0.x (package `xunit.v3.mtp-v2`) on Microsoft Testing
Platform v2, .NET 10 SDK `dotnet test` in MTP mode, Microsoft.AspNetCore.Mvc.Testing 10.0.x,
Testcontainers 4.17, Microsoft.Extensions.TimeProvider.Testing 10.x, Shouldly 4.3, FsCheck 3.6,
dotnet-stryker 5.1. The fixtures below compiled against those versions; the clock and property
tests ran. Docker was not available in the verification environment, so the container fixture was
compiled but not run.

What to test, mocking boundaries and determinism are in `writing-tests` (TST-1 to TST-13). This file
is the .NET toolchain and idiom.

## Contents
- NET-22 Deterministic tests
- The stack
- Fixtures
- Property and mutation testing

---

### NET-22 · MUST · Make tests deterministic: fake time, real HTTP pipeline, the test's cancellation token
**Why:** `Thread.Sleep`/`Task.Delay` in tests are slow when generous and flaky when tight (TST-5,
CONC-7). Testing a controller by `new`-ing it skips routing, model binding, filters, authorization and
the exception handler, which is where most HTTP bugs live.

**Bad / good:**
```csharp
// Bad: real time, flaky and slow.
var cache = new TokenCache(TimeProvider.System);
await Task.Delay(TimeSpan.FromSeconds(61));
Assert.Null(cache.Get("k"));

// Good: advance a fake clock; delays and timers built on TimeProvider fire immediately.
var clock = new FakeTimeProvider(new DateTimeOffset(2026, 11, 28, 9, 0, 0, TimeSpan.Zero));
var cache = new TokenCache(clock);
cache.Set("k", "v", ttl: TimeSpan.FromSeconds(60));
clock.Advance(TimeSpan.FromSeconds(61));
cache.Get("k").ShouldBeNull();
```
Pass `TestContext.Current.CancellationToken` to async calls in tests, so a cancelled or timed-out run
stops promptly; xUnit v3's analyzer (xUnit1051) suggests it.

**Enforced by:** RS0030 on `Thread.Sleep` (template `BannedSymbols.txt`; the test glob in `.editorconfig`
does not relax it); `Task.Delay` with real time in tests is review.

**Doesn't apply when:** a test of the timing behaviour of real infrastructure (a load test, a soak test),
which doesn't belong in the unit or integration suite anyway.

**Source:** FakeTimeProvider, https://learn.microsoft.com/dotnet/api/microsoft.extensions.time.testing.faketimeprovider ;
integration tests in ASP.NET Core, https://learn.microsoft.com/aspnet/core/test/integration-tests

---

## The stack
| Concern | Default | Note |
|---|---|---|
| Runner | xUnit v3, package `xunit.v3.mtp-v2` | 4.0 (Aug 2026) dropped official support for MTP v1. Test projects are executables (`OutputType Exe`). In `global.json`, `"test": { "runner": "Microsoft.Testing.Platform" }` makes `dotnet test` use MTP natively. Keep `xunit.runner.visualstudio` and `Microsoft.NET.Test.Sdk` only while some environment still needs VSTest. |
| Assertions | Shouldly or xUnit `Assert` | For an existing FluentAssertions suite, either migrate to AwesomeAssertions (the Apache-2.0 fork, close to drop-in) or pin FluentAssertions 7.x, the last Apache-2.0 line; don't start new suites on 8.x without a licence (NET-20). |
| Test doubles | Real objects and fakes first; NSubstitute when a double must verify an outgoing call | Substitute interfaces of unmanaged dependencies only, never concrete classes or your own `DbContext` (TST-2). Keep Moq in a suite that already uses it rather than mixing libraries (TST-12). |
| Naming | The repo's convention; `Method_StateUnderTest_ExpectedBehavior` is common | One convention per test project. |
| HTTP | `WebApplicationFactory<Program>` | Override configuration with `UseSetting`, replace services in `ConfigureServices`/`ConfigureTestServices`. |
| Database | Testcontainers (`Testcontainers.PostgreSql`, `.MsSql`) | One container per test class or collection, migrations applied once, data isolated per test (NET-16). |
| Clock | `FakeTimeProvider` | Register as the `TimeProvider` singleton in the factory. |
| Outbound HTTP | A fake `HttpMessageHandler` or WireMock.Net behind the typed client | Not a mock of your own client interface (TST-2). |
| Properties | FsCheck (`FsCheck.Xunit.v3`) | TST-6. |
| Mutation | Stryker.NET (`dotnet-stryker` tool) | On critical modules, not the whole solution (TST-7). |

If the repo already uses NUnit or MSTest, keep it (TST-12); everything here except the attribute names carries over.

## Fixtures
```csharp
public sealed class PostgresFixture : IAsyncLifetime
{
    private readonly PostgreSqlContainer _container = new PostgreSqlBuilder("postgres:17-alpine").Build();

    public string ConnectionString => _container.GetConnectionString();

    public async ValueTask InitializeAsync() => await _container.StartAsync(TestContext.Current.CancellationToken);

    public async ValueTask DisposeAsync() => await _container.DisposeAsync();
}

public sealed class ShopApiFactory(PostgresFixture postgres) : WebApplicationFactory<Program>
{
    public FakeTimeProvider Clock { get; } = new(new DateTimeOffset(2026, 11, 28, 9, 0, 0, TimeSpan.Zero));

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseSetting("ConnectionStrings:Shop", postgres.ConnectionString);
        builder.ConfigureTestServices(services => services.Replace(ServiceDescriptor.Singleton<TimeProvider>(Clock)));
    }
}
```
Notes:
- `ConfigureTestServices` (from `Microsoft.AspNetCore.TestHost`) runs after the app's own registrations,
  so the replacement visibly wins; plain `ConfigureServices` also works with minimal hosting but hides
  that ordering.
- xUnit v3's `IAsyncLifetime` returns `ValueTask`. Testcontainers 4.x takes the image in the builder
  constructor; pin a tag, never `latest`.
- Apply migrations to the container in the fixture (the one place `MigrateAsync` is legitimate; suppress
  RS0030 there with the reason) or run the same bundle the pipeline uses.
- Reset data between tests with a transaction rolled back at the end, or a tool such as Respawn; don't
  share mutable rows between tests.
- A cross-tenant test belongs in every suite with tenancy: create a row as tenant A, query as tenant B
  through the real API, expect 404 (NET-15, SEC-1).

## Property and mutation testing
- FsCheck: `[Property]` methods take generated arguments; use them for round-trips (serialize then
  deserialize, map then map back), invariants (a page never exceeds the maximum size) and parsers.
- Stryker.NET: `dotnet tool install dotnet-stryker` as a local tool, run on one project with
  `--mutate` scoped to the critical module, and track the score on changed code rather than chasing a
  global number.
