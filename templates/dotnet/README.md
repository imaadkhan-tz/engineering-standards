# .NET templates

Files `/standards:setup` installs into a .NET solution. Rationale for every setting is in
`skills/dotnet-standards/references/build-baseline.md`; rule IDs (NET-n) in comments refer to that skill.

Verified on 2026-11-28 with the .NET 10.0.1xx SDK: a sample solution (domain, EF Core infrastructure,
ASP.NET Core API, two xUnit v3 test projects) built clean with these files under warnings-as-errors,
`CI=true` restore ran in locked mode, the architecture tests passed, and a project of planted
violations confirmed that each banned API and gated analyzer rule fires.

## Files and how setup merges them

| File | Goes to | If the file already exists |
|---|---|---|
| `Directory.Build.props` | Solution root | Don't overwrite. Add the missing properties one group at a time; the repo's existing values win until a change deliberately replaces them. |
| `Directory.Packages.props` | Solution root | Don't overwrite. Keep the repo's `PackageVersion` items; add the two analyzer `GlobalPackageReference` items. If the repo doesn't use central package management yet, migrating is its own change (see build-baseline.md, "Rolling the baseline into an existing solution"). The Application and Tests groups are examples: keep only packages the solution uses. |
| `.editorconfig` | Solution root | Merge: append the `[*.cs]` analyzer severities that are not already set. Never change the repo's formatting or naming settings. Adjust the `[tests/**.cs]` glob to the repo's test folder. |
| `BannedSymbols.txt` | Solution root, next to `Directory.Build.props` | Merge line by line. `Directory.Build.props` adds it to every project as an `AdditionalFiles` item. |
| `global.json` | Solution root | Don't overwrite an existing SDK pin. Add the `test.runner` entry only if the test projects use xUnit v3 on Microsoft Testing Platform. |
| `ArchitectureTests.cs` | A test project (for example `tests/<Solution>.ArchitectureTests/`) | Never overwrite. Copy, then edit only the `SolutionMap` class: assemblies, bounded-context namespaces, global entities, and how to construct the `DbContext`. Delete a test only when its invariant doesn't exist in the system. |

## After installing
1. `dotnet restore --force-evaluate` to create `packages.lock.json` files; commit them.
2. `dotnet build` and fix, or deliberately set to `none` with a reason, every new diagnostic. Don't
   turn off `TreatWarningsAsErrors` to get a green build.
3. `dotnet test` including the architecture tests.
4. In CI, keep `CI=true` (GitHub Actions sets it) or `TF_BUILD` (Azure Pipelines sets it) so restore
   runs in locked mode.

## Versions
Package versions in `Directory.Packages.props` were the latest stable releases for a .NET 10 solution
on 2026-11-28. Let Dependabot or Renovate move them; never edit them back to floating ranges.
