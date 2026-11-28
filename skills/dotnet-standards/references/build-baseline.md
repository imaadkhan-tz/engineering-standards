# Build baseline

Last verified: 2026-11-28. Assumes .NET 10 SDK (10.0.1xx), C# 14, NuGet 7.x,
Microsoft.CodeAnalysis.BannedApiAnalyzers 5.6, Microsoft.VisualStudio.Threading.Analyzers 18.12.
Every setting below was built with the SDK on that date against the files in `templates/dotnet/`,
including a project of planted violations to confirm each rule ID fires.

## Contents
- NET-4 Gate the build
- What each setting buys you
- Analyzer rule IDs worth gating on
- Banned APIs
- Optional analyzer packs
- Rolling the baseline into an existing solution

---

### NET-4 · MUST · Gate the build from one `Directory.Build.props`
**Why:** A rule that only exists in a document is followed until the first deadline. Nullable warnings,
analyzer findings and vulnerable packages that are merely warnings accumulate into hundreds, at which
point nobody reads them. A common starting state is a solution with no `Directory.Build.props`, no
nullable context, no central package versions and no analyzer configuration, where every quality rule
is prose.

**Bad / good:**
```xml
<!-- Bad: per-project settings that drift, floating versions, warnings nobody reads. -->
<PropertyGroup>
  <Nullable>disable</Nullable>
</PropertyGroup>
<ItemGroup>
  <PackageReference Include="Npgsql.EntityFrameworkCore.PostgreSQL" Version="10.*" />
</ItemGroup>

<!-- Good: Directory.Build.props at the repo root (excerpt; full file in templates/dotnet/). -->
<PropertyGroup>
  <Nullable>enable</Nullable>
  <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  <AnalysisLevel>latest-recommended</AnalysisLevel>
  <EnforceCodeStyleInBuild>true</EnforceCodeStyleInBuild>
  <RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
  <NuGetAuditMode>all</NuGetAuditMode>
</PropertyGroup>
<!-- .csproj: <PackageReference Include="Npgsql.EntityFrameworkCore.PostgreSQL" /> with the version in Directory.Packages.props. -->
```
**Enforced by:** the build itself (`TreatWarningsAsErrors`); `NU1004` in CI when the lock file is stale;
`NU1901`-`NU1904` for vulnerable packages; `NU1008` when a project sets a version under central management.

**Doesn't apply when:** a legacy solution has thousands of existing warnings. Then turn on
`TreatWarningsAsErrors` for new projects first, and for old ones use `WarningsAsErrors` with a growing
list of rule IDs; never leave the baseline off everywhere because one project is noisy.

**Source:** Code analysis overview, https://learn.microsoft.com/dotnet/fundamentals/code-analysis/overview ;
Central Package Management, https://learn.microsoft.com/nuget/consume-packages/central-package-management ;
NuGet auditing, https://learn.microsoft.com/nuget/concepts/auditing-packages

---

## What each setting buys you

| Setting | Effect | Notes |
|---|---|---|
| `Nullable=enable` | Null-state analysis on every reference type. | New code only meets the bar if the whole project is enabled; file-level `#nullable enable` is a migration tool. |
| `TreatWarningsAsErrors=true` | Every warning, including NuGet audit and analyzer warnings, fails the build. | Pair with `.editorconfig` severities so "warning" means "must fix". |
| `AnalysisLevel=latest-recommended` | Turns on the recommended CA rule set for the SDK's version and moves with SDK upgrades. | `latest-all` plus curated `none` entries is the stricter alternative; expect a triage day. |
| `EnforceCodeStyleInBuild=true` | IDE-prefixed style rules run in `dotnet build`, so CI enforces what the IDE shows. | IDE0005 (unused usings) only reports when documentation generation is on; the template sets `GenerateDocumentationFile` and silences `CS1591` for that reason. Published libraries re-enable CS1591. |
| `ManagePackageVersionsCentrally=true` | Versions live in `Directory.Packages.props`; projects reference packages by name. | `CentralPackageTransitivePinningEnabled` lets one `PackageVersion` lift a vulnerable transitive dependency. |
| `GlobalPackageReference` | Adds an analyzer to every project as a private build asset. | Use only for analyzers; runtime packages stay explicit per project. |
| `RestorePackagesWithLockFile=true` + `RestoreLockedMode` in CI | `packages.lock.json` is committed; CI restore fails (`NU1004`) if the graph differs. | Equivalent to `dotnet restore --locked-mode`. The template keys it on `CI` (GitHub Actions) and `TF_BUILD` (Azure Pipelines). |
| `NuGetAudit=true`, `NuGetAuditMode=all` | Restore checks direct and transitive packages against the GitHub Advisory Database. | `all` is the default for `net10.0` and later; explicit so older targets match. Accept an advisory with a `NuGetAuditSuppress` item and a reason, never by lowering `NuGetAuditLevel`. |
| `ContinuousIntegrationBuild`, `Deterministic` | Reproducible binaries and normalized source paths in PDBs. | Only on CI; local builds keep full paths for debugging. |

Dependency injection validation (`ValidateScopes`, `ValidateOnBuild`) is code, not build configuration;
see `aspnetcore.md`, NET-7.

## Analyzer rule IDs worth gating on
The template `.editorconfig` sets these. Each was confirmed to fire on a planted violation with the
.NET 10 SDK.

| ID | Catches | Rule |
|---|---|---|
| CA2016 | A `CancellationToken` parameter in scope that is not forwarded. | NET-2 |
| CA1849 | A synchronous call where the same type has an async overload, inside an async method. | NET-1 |
| CA2012 | A `ValueTask` consumed twice or read before completion. | NET-1 |
| VSTHRD002 | `.Result`, `.Wait()`, `GetAwaiter().GetResult()`. | NET-1 |
| VSTHRD100 | `async void` methods. | NET-3 |
| VSTHRD103 | A sync method called where an async version exists, inside an async method. | NET-1 |
| VSTHRD110 | An un-awaited task returned from a call in a non-async method. Inside async methods the compiler reports CS4014 instead. | NET-3 |
| CA2254 | A non-constant (interpolated or concatenated) log message template. | NET-8 |
| CA2017 | Placeholder count differs from argument count in a log call. | NET-8 |
| CA1873 | An expensive argument evaluated for a log call that may be disabled (new in the .NET 10 SDK). | NET-8 |
| CA1031 | `catch (Exception)` without rethrow. Suppress locally at the one boundary handler. | handling-errors ERR-1 |
| CA2200 | `throw ex;` (resets the stack trace). | handling-errors ERR-3 |
| CA1852 | An internal type with no subtypes that is not sealed. | NET-17 |
| CA1305, CA1310 | Culture-sensitive parsing, formatting and comparison. | review |
| EF1002 | An interpolated string passed to `FromSqlRaw` or `ExecuteSqlRaw`. | NET-13 |
| RS0030 | Any symbol listed in `BannedSymbols.txt`. | several |

Not caught by any of these, so left to review: EF Core's synchronous `ToList()`/`First()` inside an
async method (the async overloads live on a different static class, so CA1849, VSTHRD103 and
Meziantou MA0042 all miss them), and a controller action with no `CancellationToken` parameter at all
(CA2016 needs a token in scope; Meziantou MA0040 does catch this one, suggesting
`HttpContext.RequestAborted`).

`CA2007` (`ConfigureAwait`) stays off in applications: ASP.NET Core has no `SynchronizationContext`.
Turn it on for libraries published to unknown hosts, scoped by folder in `.editorconfig`.

## Banned APIs
`Microsoft.CodeAnalysis.BannedApiAnalyzers` reads `BannedSymbols.txt` (added as an `AdditionalFiles`
item) and reports `RS0030` at each use. Entries use documentation comment IDs. Two details that cost
time when they are wrong:
- `M:` matches one exact signature. An ID without a parameter list matches only the parameterless
  overload: `M:System.Threading.Thread.Sleep` bans nothing, because both overloads take a parameter.
  List each overload. `T:` bans a type and all its members.
- The analyzer also runs on generated code. Banning `TaskAwaiter.GetResult` breaks the xUnit v3
  generated entry point, so the template leaves `GetAwaiter().GetResult()` to VSTHRD002.

The template bans sync waits, `Thread.Sleep`, the ambient clock, `new HttpClient()` (parameterless
only, so the long-lived `new HttpClient(handler)` stays legal), `BinaryFormatter`, EF Core's
`Migrate`/`MigrateAsync` and the lazy-loading proxies. Entries for types a project doesn't reference
are inert. A justified exception is a local `#pragma warning disable RS0030` with the reason on the
same line.

## Optional analyzer packs
Add one at a time through `GlobalPackageReference`, and budget time to triage the first run.

| Package | Worth it for | Watch out for |
|---|---|---|
| Meziantou.Analyzer | MA0040 (token available but not passed, including `RequestAborted`), MA0042 (blocking call in async method), MA0011 (culture). | MA0048 (file name equals type name) and MA0004 (`ConfigureAwait`) are noisy in services; set them to `none` if the repo doesn't follow them. |
| Roslynator.Analyzers | Simplifications and dead code. | Many style rules overlap with IDE rules; pick one owner per rule. |
| SonarAnalyzer.CSharp | Bug patterns and security hotspots. | Large rule set; start from its default profile, not "all". |

`Microsoft.VisualStudio.Threading.Analyzers` is in the template by default because VSTHRD002/100/103/110
catch the async failures this pack ranks first. Its JoinableTaskFactory rules (VSTHRD001, 003, 004, 010)
target UI and Visual Studio extension code; VSTHRD003 is set to `none` in the template.

## Rolling the baseline into an existing solution
1. Add `Directory.Packages.props` and move every version into it; build. Done when no `.csproj` has a
   `Version` attribute on a `PackageReference`.
2. Add `Directory.Build.props` with `TreatWarningsAsErrors=false` first; count warnings per rule ID.
3. Fix or deliberately set to `none` each rule ID with a recorded reason, then turn
   `TreatWarningsAsErrors` on. Nullable goes project by project, starting at the domain.
4. Generate lock files (`dotnet restore --force-evaluate`), commit them, and turn on locked mode in CI.
Each step is its own pull request; none of them changes behaviour.
