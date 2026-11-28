# Test stack: Python and .NET specifics

Last verified: 2026-11-28. Assumes Python 3.12–3.15 with uv, pytest 9.x, pytest-asyncio 1.x, Hypothesis 6.x,
testcontainers 4.15+, mutmut 3.x; .NET 10 SDK, xUnit v3, Testcontainers for .NET 4.x, FsCheck 3.x, Stryker.NET.

These are the defaults for a repo with no test stack yet, and the settings that matter when extending one. If the
repo already has a stack, it wins (TST-12). The language packs (`python-standards`, `dotnet-standards`) carry the
full project configuration; this file covers only what testing needs.

## Contents
- Python: pytest configuration
- Python: the library set
- Python: lint rules for tests
- Python: coverage and mutation
- .NET: xUnit v3 project
- .NET: integration tests
- .NET: assertions and doubles
- .NET: banned APIs, coverage and mutation

## Python: pytest configuration

pytest 9 reads native TOML from `[tool.pytest]` and has a single `strict` switch that turns on
`strict_config`, `strict_markers`, `strict_parametrization_ids` and `strict_xfail`.

```toml
[tool.pytest]
minversion = "9.0"
testpaths = ["tests"]
strict = true                       # future strictness options also turn on: fine with a locked pytest (uv.lock)
addopts = ["-ra", "--import-mode=importlib"]
filterwarnings = ["error"]          # add narrow, commented ignores for third-party warnings you cannot fix
markers = ["slow: takes more than a second", "contract: runs against a real external sandbox"]
asyncio_mode = "strict"             # pytest-asyncio: async tests opt in with @pytest.mark.asyncio
asyncio_default_fixture_loop_scope = "function"   # unset, pytest-asyncio 1.x warns; with "error" above, pytest aborts
```
For pytest 8.x, use `[tool.pytest.ini_options]` with `addopts = ["--strict-markers", "--strict-config", ...]` and
`xfail_strict = true` (pytest 9 renamed it `strict_xfail` and keeps the old name as an alias).

What each setting buys:
- `strict_markers`: a typo in `@pytest.mark.slwo` is an error, not a silently unselected test.
- `strict_xfail`: an `xfail` test that starts passing fails the run, so stale xfails get removed.
- `strict_parametrization_ids`: duplicate parametrize ids are an error instead of being silently renamed.
- `filterwarnings = ["error"]`: deprecations surface in your tests, not in production after an upgrade. Example:
  importing `testcontainers.postgres` in 4.15+ raises a `DeprecationWarning` (use
  `testcontainers.community.postgres`), which this setting turns into a failure you fix immediately.
- `asyncio_default_fixture_loop_scope`: pytest-asyncio 1.x emits a `PytestDeprecationWarning` at start-up when it
  is unset, which `filterwarnings = ["error"]` turns into an internal error before any test runs. (Checked with
  pytest 9.2.0 and pytest-asyncio 1.5.0.)
- `--import-mode=importlib`: test modules do not need unique basenames and do not mutate `sys.path`.

## Python: the library set

| Need | Default | Notes |
|---|---|---|
| Runner | pytest | Plain `assert`; pytest's rewriting gives good failure messages. |
| Async tests | pytest-asyncio (strict mode) or the AnyIO plugin | Pick one per repo. pytest-asyncio 1.0 removed the deprecated `event_loop` fixture. |
| Doubles | hand-written fakes at your ports; `unittest.mock.create_autospec` when a mock is justified | Use pytest-mock only if the repo already does. |
| Database | testcontainers (`testcontainers.community.postgres`) | See [test-doubles.md](test-doubles.md) for the fixture. |
| Time | an injected clock; `time-machine` for code you cannot change yet | Prefer injection: it also documents the dependency. |
| Order and parallelism | pytest-randomly, pytest-xdist | `-p no:randomly` and `--randomly-seed=<n>` to reproduce an order failure. |
| Properties | Hypothesis | See [property-testing.md](property-testing.md). |
| HTTP APIs | the framework's test client (`fastapi.testclient.TestClient`, `httpx.AsyncClient` with `ASGITransport`) | Goes through routing, validation and middleware. |
| Outbound HTTP in adapter tests | `respx` (httpx) or recorded responses | Only in the adapter's own tests; elsewhere fake the port. |

## Python: lint rules for tests

Enable ruff's `PT` (flake8-pytest-style) and `B` rules for tests, and relax `S101` (assert) for test files only:
```toml
[tool.ruff.lint]
extend-select = ["PT", "B", "DTZ", "ASYNC", "PLR0124"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]
```
Rules that catch weak tests: `PT011` (`pytest.raises` too broad), `PT012` (`pytest.raises` block with several
statements), `PT017` (assert on the exception inside `except`), `PT018` (composite assertion: split it), `B017`
(`pytest.raises(Exception)`), `PT009` / `PT027` (unittest-style assertions in pytest), `PLR0124` (comparison with
itself). `DTZ005` flags `datetime.now()` without a timezone; `ASYNC251` flags `time.sleep` inside async code.

## Python: coverage and mutation

```bash
uv run pytest --cov=src --cov-branch --cov-report=xml
uv run diff-cover coverage.xml --compare-branch=origin/main --fail-under=90   # floor on changed lines
uv run mutmut run "billing.allocation*"        # critical module only; mutants are selected by name glob
uv run mutmut results                          # surviving mutants: missing tests or dead code
uv run mutmut browse                           # inspect survivors interactively
```
mutmut 3 runs on Linux, macOS and Windows (slower on Windows, which has no `fork`) and re-tests only mutants in
functions whose source changed since the last run. Keep mutation runs out of the per-commit gate; run them nightly
or on PRs that touch critical modules.

## .NET: xUnit v3 project

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <OutputType>Exe</OutputType>                    <!-- v3 test projects are executables -->
    <Nullable>enable</Nullable>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="xunit.v3" />          <!-- versions in Directory.Packages.props (CPM) -->
    <PackageReference Include="xunit.runner.visualstudio" />
    <PackageReference Include="Microsoft.NET.Test.Sdk" />
  </ItemGroup>
</Project>
```
v3 changes that affect how tests are written:
- `IAsyncLifetime` now inherits `IAsyncDisposable`; `InitializeAsync` and `DisposeAsync` return `ValueTask`.
- `TestContext.Current.CancellationToken` is cancelled when the test is cancelled or times out. Pass it to every
  async call; analyzer `xUnit1051` flags calls that accept a token and do not get this one.
- `Assert.Skip`, `Assert.SkipUnless` and `Assert.SkipWhen` skip dynamically. A skip still needs a reason that names
  an owner or an environment condition, never "flaky".
- Analyzer `xUnit1031` flags blocking on tasks (`.Result`, `.Wait()`) inside tests.

## .NET: integration tests

- `WebApplicationFactory<Program>` (package `Microsoft.AspNetCore.Mvc.Testing`) runs the real pipeline in memory:
  routing, model binding, filters, middleware, DI. Replace only unmanaged dependencies, in `ConfigureTestServices`.
- `Testcontainers.PostgreSql` (or `Testcontainers.MsSql`) for the database, with real EF Core migrations applied
  (`Database.MigrateAsync()`), not `EnsureCreated()`.
- Microsoft's EF Core testing guidance says the in-memory provider is highly discouraged for testing; SQLite in
  memory differs from SQL Server and PostgreSQL in types, constraints and SQL.
- Fixture example: [test-doubles.md](test-doubles.md), "Real database and HTTP pipeline: .NET".

## .NET: assertions and doubles

| Need | Default | Notes |
|---|---|---|
| Assertions | xUnit `Assert`, or Shouldly | FluentAssertions v8 requires a paid licence for commercial use; v7 stays Apache-2.0 but gets only fixes. Do not add it to a repo that does not already use it. |
| Doubles | hand-written fakes for your ports; NSubstitute or Moq only if the repo already uses one | Never mock concrete classes or the class under test. |
| Time | `TimeProvider` injected; `FakeTimeProvider` (`Microsoft.Extensions.TimeProvider.Testing`) in tests | `Advance(TimeSpan)` and `SetUtcNow(DateTimeOffset)` move time. |
| Properties | FsCheck with `FsCheck.Xunit.v3` | See [property-testing.md](property-testing.md). |
| Architecture rules | NetArchTest or ArchUnitNET | Layering and tenancy invariants as tests (see `dotnet-standards`). |

## .NET: banned APIs, coverage and mutation

Ban the nondeterministic APIs in production code with `Microsoft.CodeAnalysis.BannedApiAnalyzers` (diagnostic
`RS0030`) and a `BannedSymbols.txt`:
```text
P:System.DateTime.Now;Use TimeProvider
P:System.DateTime.UtcNow;Use TimeProvider
P:System.DateTimeOffset.Now;Use TimeProvider
P:System.DateTimeOffset.UtcNow;Use TimeProvider
M:System.Threading.Thread.Sleep(System.Int32);Await a signal instead
```
Coverage and mutation:
```bash
dotnet test --collect:"XPlat Code Coverage"              # coverlet.collector under VSTest
dotnet tool install --global dotnet-stryker
dotnet stryker --since:main                               # mutate only code changed since main
```
In `stryker-config.json`, `thresholds` has `high` (default 80), `low` (60) and `break` (0). Set `break` above 0 on
critical projects so a falling mutation score fails the run; `mutate` limits which files are mutated.

**Sources:** pytest configuration reference, https://docs.pytest.org/en/stable/reference/reference.html and
https://docs.pytest.org/en/stable/reference/customize.html ; pytest-asyncio changelog,
https://pytest-asyncio.readthedocs.io/en/stable/reference/changelog.html ; testcontainers-python,
https://testcontainers-python.readthedocs.io/ ; mutmut, https://mutmut.readthedocs.io/ ; ruff rules,
https://docs.astral.sh/ruff/rules/ ; xUnit.net v3 migration guide, https://xunit.net/docs/getting-started/v3/migration ;
xUnit.net "What's new in v3", https://xunit.net/docs/getting-started/v3/whats-new ; xUnit analyzers xUnit1031 and
xUnit1051, https://xunit.net/xunit.analyzers/rules/ ; Microsoft, "Integration tests in ASP.NET Core",
https://learn.microsoft.com/aspnet/core/test/integration-tests ; Microsoft, "Choosing a testing strategy" (EF Core),
https://learn.microsoft.com/ef/core/testing/choosing-a-testing-strategy ; Testcontainers for .NET,
https://dotnet.testcontainers.org/modules/postgres/ ; Xceed, Fluent Assertions FAQ,
https://xceed.com/fluent-assertions-faq/ ; Stryker.NET configuration,
https://stryker-mutator.io/docs/stryker-net/configuration/ ; Microsoft, `FakeTimeProvider`,
https://learn.microsoft.com/dotnet/api/microsoft.extensions.time.testing.faketimeprovider
