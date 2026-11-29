---
name: dotnet-standards
description: Use when writing, reviewing or refactoring C# or .NET code, project files, Directory.Build.props, Directory.Packages.props, ASP.NET Core endpoints, EF Core queries or migrations, or .NET tests, and when upgrading a .NET 8 or 9 service.
paths:
  - "**/*.cs"
  - "**/*.csproj"
  - "**/*.sln"
  - "**/*.slnx"
  - "**/Directory.Build.props"
  - "**/Directory.Packages.props"
---

# .NET standards

.NET gives you a strong compiler, mature analyzers and a framework that already solves most
infrastructure problems: pooled HTTP connections, resilience pipelines, problem details, options
validation, rate limiting, an injectable clock. Most bad .NET service code ignores those and
hand-rolls a weaker copy, or blocks on async code that the framework would have run efficiently.
The aim here is that the build itself rejects the common failures (warnings are errors, banned APIs
fail the build, architecture rules are tests), and that the code uses the framework's own answer
before inventing one. Targets .NET 10 (LTS) and C# 14. General principles live in the topic skills;
this pack holds only what is specific to .NET.

## When to use
- Writing or reviewing any `.cs`, `.csproj`, `.sln`/`.slnx` or `Directory.*.props` file.
- Adding an ASP.NET Core endpoint, middleware, hosted service, typed `HttpClient` or options class.
- Writing an EF Core query, `DbContext` configuration, migration or persistence test.
- Setting up a new solution, or upgrading a service from .NET 8 or 9.

## When not to use
- Frontend code (Blazor UI, MAUI, WPF): out of scope for this pack.
- Language-neutral questions (error design, retries, API shape, schema evolution): open the topic
  skill named in each rule below. This pack adds the .NET idiom, not the principle.

## Process
1. **Read the build baseline first.** Open `Directory.Build.props`, `Directory.Packages.props`,
   `.editorconfig`, `global.json` and one `.csproj` before writing code. Note the target framework,
   nullable state, analyzer level and test stack. Done when you can say which analyzers gate the
   build and which libraries the repo already uses for tests, mapping and handlers.
2. **Fill missing baseline pieces only when asked or when starting a solution.** If the repo has no
   `Directory.Build.props` or central package management, say so and propose
   `/standards:setup`; don't retrofit a baseline into an unrelated change. Done when the gap is
   either fixed in its own change or reported.
3. **Write with the framework's primitives.** For each piece of infrastructure the change needs
   (HTTP calls, errors, configuration, time, logging, data access), use the built-in answer in the
   rules below. Done when the diff contains no hand-rolled retry loop, exception-to-response
   mapping, clock wrapper or `HttpClient` lifetime management.
4. **Make async and cancellation complete.** Every new async path accepts a `CancellationToken`
   and passes it to every call that takes one; nothing blocks on a task. Done when `dotnet build`
   is clean with CA2016, VSTHRD002 and RS0030 active, and a search of the diff for `.Result`,
   `.Wait(`, `GetResult()` and `Task.Run(` finds nothing unjustified.
5. **Check query shape for every EF Core change.** Read the SQL (`ToQueryString()` or the
   `Microsoft.EntityFrameworkCore.Database.Command` log) for each new or changed query. Done when
   each query is one round trip, bounded, projected, and filtered by tenant where the data is
   tenant-owned.
6. **Prove it.** Run `dotnet build -warnaserror` (or the repo's build with
   `TreatWarningsAsErrors`), `dotnet test`, and the architecture tests. Persistence tests run
   against the real engine. Done when you can paste the output of each command from this session.

## Rules
Ordered by impact. Full entries, with examples and exceptions, are in the references.

- NET-1: Await all the way down; never block on a task (`.Result`, `.Wait()`, `GetAwaiter().GetResult()`, `Thread.Sleep`).
- NET-2: Accept a `CancellationToken` in every async method on a request or job path and pass it to every call that takes one.
- NET-3: Don't wrap work in `Task.Run` inside request code, and never start untracked fire-and-forget work; hand it to a hosted service or a queue.
- NET-4: Gate the build: nullable enabled, warnings as errors, `latest-recommended` analysis, central package versions, locked restore and NuGet audit, from one `Directory.Build.props`.
- NET-5: Get `HttpClient` from `IHttpClientFactory` (typed clients) with `AddStandardResilienceHandler`, and disable retries for non-idempotent methods.
- NET-6: Map exceptions to RFC 9457 responses once, with `AddProblemDetails` and an `IExceptionHandler`; no try/catch-to-status-code in endpoints.
- NET-7: Validate options and the DI graph at startup: `ValidateOnStart`, and `ValidateScopes` plus `ValidateOnBuild` in every environment.
- NET-8: Log with constant message templates and named placeholders; use `[LoggerMessage]` on hot paths.
- NET-9: Inject `TimeProvider` for every read of the clock and every timer; never call `DateTime.Now`/`UtcNow`.
- NET-10: Project read queries into DTOs with `Select`, and bound them with keyset or offset pagination and a maximum page size.
- NET-11: Keep `IQueryable` and `DbContext` inside the data-access code; return materialized, bounded results.
- NET-12: Prevent N+1 and cartesian explosion: no lazy-loading proxies, projection over `Include`, `AsSplitQuery` when including several collections.
- NET-13: Write in sets with `ExecuteUpdateAsync`/`ExecuteDeleteAsync`; raw SQL only through `FromSql`/`SqlQuery` with interpolated parameters.
- NET-14: Apply migrations from the deploy pipeline (bundle or idempotent script), never `Database.Migrate()` at application startup.
- NET-15: Enforce tenancy with named global query filters, and assert in an architecture test that every tenant-owned entity has one.
- NET-16: Test persistence against the real database engine in a container (Testcontainers), never the EF in-memory provider.
- NET-17: Seal classes by default; use records for DTOs and value objects; return `IReadOnlyList<T>`/`IReadOnlyCollection<T>`.
- NET-18: Treat a null-forgiving `!` as a claim that needs a comment; prefer nullable attributes and `ArgumentNullException.ThrowIfNull` at public boundaries.
- NET-19: Keep controllers, endpoints and message consumers thin (bind, authorize, dispatch); pick one handler style per solution.
- NET-20: Don't add MediatR, AutoMapper or FluentAssertions by default; each is now commercially licensed and adds indirection the code rarely needs.
- NET-21: Encode layer and bounded-context boundaries as architecture tests that run in CI.
- NET-22: Make tests deterministic: `FakeTimeProvider` instead of sleeps, `WebApplicationFactory` for HTTP, and the test's `CancellationToken`.
- NET-23: Make System.Text.Json reject unknown members, nulls in non-nullable members, missing record parameters and quoted numbers at the API boundary.

## Upgrading .NET 8 services
.NET 8 (LTS) and .NET 9 (STS) both left support on 10 November 2026; they get no more security
fixes. Move to .NET 10 (LTS, supported to 14 November 2028). .NET 11 (STS, with C# 15) shipped on
10 November 2026; because STS releases now get 24 months, it ends support on the same day as .NET 10.
Choose .NET 11 only for a C# 15 feature you need; the LTS has a longer patch history and wider
library support. The upgrade checklist:
- Change `TargetFramework` to `net10.0` and pin the SDK in `global.json`. Move every
  `Microsoft.*` and EF Core package to the matching 10.0.x line in one change.
- Fix new build output rather than suppressing it: `NU1510` (a package reference the framework now
  provides; remove it) and new `NU1901`-`NU1904` audit hits, since `NuGetAuditMode` now defaults to
  `all` for `net10.0` and audits transitive packages.
- EF Core 9 throws on `Migrate` when the model has pending changes, and when migrations run inside
  an explicit transaction. Read the EF Core 9 and 10 breaking-change lists before the upgrade PR.
- Replace hand-rolled Polly v7 policies with `AddStandardResilienceHandler` (NET-5), and
  `DateTime.UtcNow` with `TimeProvider` (NET-9), as separate changes from the framework bump.
- Prove it with the full test suite and one deployed environment before production.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "`.Result` is fine here, it's a quick call." | Each blocked request holds a pool thread; under load the pool starves and latency goes vertical for every endpoint, not just this one. |
| "`Task.Run` makes it non-blocking." | It moves the blocking to another pool thread and adds a context switch. In a request it is strictly worse than calling the async API. |
| "Nobody cancels these requests." | Clients time out, users navigate away, deployments drain. Without the token the database keeps working on answers nobody will read. |
| "The repository returns `IQueryable` so callers can filter." | Then every caller writes its own SQL, untested, unbounded and outside the tenant review. Expose the query you mean. |
| "I'll use the in-memory provider, it's faster." | It has no transactions, constraints or SQL semantics; the tests pass on bugs production will hit. A Postgres container starts in seconds. |
| "`Database.Migrate()` at startup is simpler, and EF 9 added a lock." | The lock stops concurrent migrators; it doesn't give you least-privilege credentials, a reviewed script, or expand/contract ordering with old instances still running. |
| "Clean Architecture is the standard .NET template." | Four projects plus a mediator and a mapper is ceremony unless you have the problem it solves. Boundaries come from architecture tests, not folder count. |
| "Everyone uses AutoMapper." | Mapping by convention hides breaking changes until runtime, and the licence changed in 2025. A hand-written `ToDto()` is greppable and checked by the compiler. |
| "The `!` is safe, I know it's not null." | Then make the type say so. A `!` without a reason is an unchecked claim that turns into a `NullReferenceException` in production. |

## Red flags
- `.Result`, `.Wait()`, `.GetAwaiter().GetResult()`, `Thread.Sleep` in non-test code.
- `async void` outside an event handler. `Task.Run(` in a controller, endpoint or handler.
- `_ = SomethingAsync();` or an un-awaited task in a request path.
- An async method signature without `CancellationToken`, or `CancellationToken.None` passed inside a request.
- `new HttpClient()` anywhere but a single static, long-lived instance over `SocketsHttpHandler`.
- `catch (Exception ex) { return StatusCode(500, ex.Message); }` in a controller.
- `$"..."` as a log message template. `DateTime.Now`, `DateTime.UtcNow`.
- `IQueryable<T>` in a public signature outside the data layer. `.ToList()` before `.Where(...)`.
- `Include(...)` feeding a read-only endpoint; `UseLazyLoadingProxies`; a query inside a `foreach`.
- `FromSqlRaw($"...")` or `ExecuteSqlRaw` with concatenation. `UseInMemoryDatabase` in a test.
- `Database.Migrate()` or `MigrateAsync()` in `Program.cs`.
- `IgnoreQueryFilters()` with no comment explaining why cross-tenant access is safe there.
- A request DTO bound with the default JSON options (no `UnmappedMemberHandling.Disallow`); `[JsonDerivedType]` missing on a polymorphic request type.
- `#pragma warning disable` or `<NoWarn>` without a reason. `null!` on a non-test field.
- A new `PackageReference` with a `Version` attribute in a solution that uses central package management.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "It builds clean." | `dotnet build` output with `TreatWarningsAsErrors` on, run in this session. | An IDE with no red squiggles. |
| "No blocking calls." | Build clean with RS0030, VSTHRD002 and CA2016 active; diff search for `.Result`/`.Wait(`. | "I used async everywhere." |
| "The query is efficient." | The generated SQL (`ToQueryString()` or the command log) showing one bounded statement. | The LINQ looks reasonable. |
| "Tenancy is enforced." | The architecture test listing every tenant-owned entity with a filter, passing; a test where tenant B can't read tenant A's row. | A filter on the entity you touched, or the architecture test alone (it proves the filter exists, not that it restricts). |
| "Persistence works." | Tests run against the real engine in a container, with output. | In-memory provider or SQLite tests passing. |
| "Startup config is valid." | The app starts with missing config and fails fast with a named option, shown once. | `ValidateDataAnnotations()` present without `ValidateOnStart()`. |

## References
- [references/build-baseline.md](references/build-baseline.md): `Directory.Build.props`, central packages, lock files, NuGet audit, analyzers, `.editorconfig`, banned APIs (NET-4). Open when creating a solution or touching build files.
- [references/async.md](references/async.md): .NET-specific async rules on top of `writing-concurrent-code` (NET-1 to NET-3). Open when writing async code, hosted services or background work.
- [references/aspnetcore.md](references/aspnetcore.md): HTTP clients, errors, options, DI validation, health, rate limiting, logging, time, JSON strictness (NET-5 to NET-9, NET-19, NET-23). Open when adding endpoints, middleware or outbound calls.
- [references/efcore.md](references/efcore.md): queries, writes, migrations, pooling, tenancy, persistence tests (NET-10 to NET-16). Open for any EF Core change.
- [references/design.md](references/design.md): types, nullability, project structure, handler style, library choices (NET-17, NET-18 and NET-20). Open when adding types, projects or dependencies.
- [references/architecture-tests.md](references/architecture-tests.md): ArchUnitNET rules for layers, contexts, tenancy and events (NET-15, NET-21). Open when adding a project, context or entity.
- [references/testing.md](references/testing.md): xUnit v3, `WebApplicationFactory`, Testcontainers, fakes, property and mutation testing (NET-22). Open when writing or reviewing .NET tests.
- Templates for `/standards:setup`: `templates/dotnet/` in this plugin (README explains the merge).
