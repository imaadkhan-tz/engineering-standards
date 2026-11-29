# Supply chain: choosing, locking, updating and shipping dependencies

Last verified: 2026-11-29. Assumes uv 0.9.17+ (0.13.x current), .NET 10 SDK with NuGet 7, OWASP Top 10:2025 A03, SLSA 1.2.

## Contents
- Before adding: the stdlib and what you already have
- Vetting a package in five minutes
- Adding it
- Lockfiles and what "locked" means per tool
- Dependency confusion and private indexes
- Updates: cooldowns, batching, reading the diff
- Vulnerability auditing
- Licences
- SBOM, signing and provenance
- uv version note

## Before adding: the stdlib and what you already have
Generated code reaches for packages that the standard library or the existing lockfile already covers. Common cases:

| Need | Python stdlib or usual existing dep | .NET built-in |
|---|---|---|
| Parse ISO 8601 dates | `datetime.fromisoformat` (3.11+ handles most ISO 8601), `zoneinfo` | `DateTimeOffset.Parse` with `CultureInfo.InvariantCulture`, `TimeZoneInfo` |
| HTTP client | `httpx` if already present; otherwise `urllib.request` for trivial scripts | `HttpClient` via `IHttpClientFactory` |
| Retry with backoff | `tenacity` if present; a ten-line loop otherwise | `Microsoft.Extensions.Http.Resilience` (Polly v8) |
| Validation and settings | Pydantic (already in most FastAPI services), `pydantic-settings` | Options pattern with `ValidateOnStart` |
| UUIDv7 | `uuid.uuid7()` (3.14+) | `Guid.CreateVersion7()` (.NET 9+) |
| TOML, JSON | `tomllib` (3.11+), `json` | `System.Text.Json` |
| Mapping objects | a function | a method or extension; no mapper library by default |
| In-process mediator | a dict or direct calls | direct handler interfaces; no mediator library by default |
| Assertions in tests | `assert` with pytest | xUnit/NUnit asserts or Shouldly |

Search the lockfile before searching the registry: `grep -i <capability> uv.lock`, `dotnet list package --include-transitive`.

## Vetting a package in five minutes
Do this from the registry and the repository, not from memory.

1. **Exists and is the right thing.** Exact name on PyPI or nuget.org; the project page links a repository; the
   repository's README names this package; the publisher is who you'd expect.
2. **Age and activity.** First release date (a brand-new package with a familiar-sounding name is the slopsquatting
   pattern), release cadence, last commit, open issues that mention security or abandonment.
3. **People.** More than one maintainer, or a foundation or company behind it, for anything on a critical path.
4. **Score.** OpenSSF Scorecard (`scorecard --repo=github.com/org/repo`, or the deps.dev page): look at
   `Maintained`, `Code-Review`, `Branch-Protection`, `Dangerous-Workflow`, `Signed-Releases`. A low score isn't a veto;
   an unexplained one is a question.
5. **Weight.** New transitive packages it brings (`uv tree --package <name>` after adding; `dotnet list package
   --include-transitive`), native extensions, install-time scripts.
6. **Licence.** The licence of the exact version, compatible with your policy (DEP-8).

Write the result in the PR. If any check fails and you still want the package, say why.

## Adding it
```bash
uv add 'httpx>=0.27'                      # writes pyproject.toml and uv.lock together
uv add --group dev 'pytest>=8.3'          # dev-only (PEP 735 group)
uv tree --package httpx                   # what came with it
```
```bash
dotnet add package Polly.Core             # with CPM, the version goes to Directory.Packages.props
```
.NET: use central package management so versions live in one place:
```xml
<!-- Directory.Packages.props -->
<Project>
  <PropertyGroup>
    <ManagePackageVersionsCentrally>true</ManagePackageVersionsCentrally>
    <CentralPackageTransitivePinningEnabled>true</CentralPackageTransitivePinningEnabled>
  </PropertyGroup>
  <ItemGroup>
    <PackageVersion Include="Polly.Core" Version="8.5.0" />
  </ItemGroup>
</Project>
```

## Lockfiles and what "locked" means per tool
| Tool | Lockfile | Hashes | CI install | What the flag does |
|---|---|---|---|---|
| uv | `uv.lock` | SHA-256 per distribution | `uv sync --locked` | Errors if the lock doesn't match `pyproject.toml`, instead of re-locking |
| uv (no check) | `uv.lock` | same | `uv sync --frozen` | Uses the lock as-is without checking it's current; use only when another step already checked |
| pip | `requirements.txt` from `uv export` or `pip-compile --generate-hashes` | `--hash=sha256:` per line | `pip install --require-hashes -r requirements.txt` | Refuses any package without a matching hash |
| NuGet | `packages.lock.json` | `contentHash` per package | `dotnet restore --locked-mode` | Fails if the project's references changed since the lock was written |

Notes:
- Commit `uv.lock` for applications and libraries alike (it locks your dev and CI environment; consumers ignore it).
- NuGet: commit lock files for applications and test projects; Microsoft advises against them for libraries. Pin the
  SDK with `global.json` so implicit SDK packages don't change the graph under locked mode.
- Never resolve conflicts in a lockfile by hand. Take one side, then re-run `uv lock` (or restore with `--force-evaluate`)
  and review the diff.
- PEP 751 `pylock.toml` is the standard interchange format; `uv export --format pylock.toml` produces it for tools
  that consume it. `uv.lock` remains uv's native lock.

## Dependency confusion and private indexes
If you use a private index, an attacker can publish the same package name on the public index with a higher version.
- **uv:** the default index strategy (`first-index`) takes a package from the first index that has it, which defends
  against this. Mark private indexes `explicit = true` and map internal packages to them:
  ```toml
  [[tool.uv.index]]
  name = "internal"
  url = "https://pkgs.example.com/simple"
  explicit = true
  [tool.uv.sources]
  acme-auth = { index = "internal" }
  ```
  Don't switch to `--index-strategy unsafe-best-match` to fix a resolution problem.
- **NuGet:** use package source mapping in `nuget.config` so each package ID pattern can come from exactly one source:
  ```xml
  <packageSourceMapping>
    <packageSource key="nuget.org"><package pattern="*" /></packageSource>
    <packageSource key="internal"><package pattern="Acme.*" /></packageSource>
  </packageSourceMapping>
  ```
- Reserve your internal prefix on the public registry where possible (nuget.org ID prefix reservation).

## Updates: cooldowns, batching, reading the diff
- Automate updates (Renovate or Dependabot) weekly, grouped by ecosystem for minor and patch, separate PRs for majors.
- Cooldown non-security updates by several days (DEP-3). Security updates skip the wait: Dependabot cooldown doesn't
  apply to security updates; Renovate vulnerability PRs default to no `minimumReleaseAge`; uv needs an
  `exclude-newer-package` override for the fixed package.
- Read the lockfile diff of every update PR: new packages, removed packages, unexpected majors. Green tests show the
  update didn't break what's tested, not that it's benign.
- Read the changelog for majors, and for any package with install-time code or broad permissions.

## Vulnerability auditing
```bash
# Python, auditing exactly the locked set (without the project itself, which has no hash)
uv export --format requirements.txt --frozen --no-emit-project --no-emit-workspace --output-file "${TMPDIR:-/tmp}/req.txt"
uvx pip-audit@2.10.1 -r "${TMPDIR:-/tmp}/req.txt" --disable-pip --strict   # exit 1 on any finding
osv-scanner scan source --lockfile uv.lock          # reads uv.lock directly

# Container images: OS packages and anything installed outside the lockfile
osv-scanner scan image --archive app.tar             # docker save app:candidate > app.tar

# .NET
dotnet list package --vulnerable --include-transitive
```
- NuGetAudit is on by default since the .NET 8 SDK; for projects targeting `net10.0` it audits transitive packages too
  (`NuGetAuditMode=all`). Turn NU1903 and NU1904 (high, critical) into errors.
- Run the audit on every PR and on a schedule against the default branch: advisories are published after merge.
- An exception records the advisory id, why it doesn't apply (the vulnerable function isn't called, the feature isn't
  enabled), and a revisit date.

## Licences
- Keep an allow-list in the repo (for example MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, MPL-2.0, PSF-2.0).
  Copyleft (GPL, AGPL) and source-available or commercial licences need an explicit decision.
- Recheck on major upgrades. Recent .NET examples: FluentAssertions 8 (commercial licence for commercial use, from
  January 2025), AutoMapper 15 and MediatR 13 (dual commercial licence with a free community tier under a revenue
  threshold, from July 2025). Pin to the last permissive major or replace them; don't upgrade by default.
- The SBOM carries licence data; feed it to the licence check rather than maintaining a second inventory.

## SBOM, signing and provenance
- **SBOM** per release artifact: `uv export --format cyclonedx1.5` for Python projects; for .NET, the CycloneDX .NET tool
  or Microsoft's `sbom-tool`; for images, generate from the image (Syft) since it includes OS packages.
- **Provenance:** GitHub artifact attestations (`actions/attest-build-provenance`) produce SLSA build provenance signed
  through Sigstore. Consumers verify with `gh attestation verify`.
- **Publishing:** Trusted Publishing (OIDC) to PyPI and nuget.org; no long-lived tokens. PyPI's publish action uploads
  PEP 740 attestations.
- **Images:** pin base images by digest, rebuild regularly for OS patches, scan each built image for known CVEs in CI
  and on a schedule (`osv-scanner scan image`), sign with cosign, deploy by digest.
- SLSA 1.2 adds a Source track to the Build track; branch protection and required review are the source-side controls.

## uv version note
Relative `exclude-newer` durations ("7 days", "P7D") arrived in uv 0.9.17. Older uv versions fail to parse them. Check
`uv --version` and run `uv self update` (or pin `required-version` under `[tool.uv]`) before relying on the setting, and
make CI use the same minimum version.

## Sources
- uv docs: resolution and cooldowns https://docs.astral.sh/uv/concepts/resolution/ ; sync and lock https://docs.astral.sh/uv/concepts/projects/sync/ ; indexes https://docs.astral.sh/uv/concepts/indexes/ ; export https://docs.astral.sh/uv/concepts/projects/export/
- uv 0.9.x changelog: https://github.com/astral-sh/uv/blob/main/changelogs/0.9.x.md
- PEP 735 (dependency groups): https://peps.python.org/pep-0735/ ; PEP 751 (`pylock.toml`): https://peps.python.org/pep-0751/
- NuGet: locking https://learn.microsoft.com/nuget/consume-packages/package-references-in-project-files#locking-dependencies ; auditing https://learn.microsoft.com/nuget/concepts/auditing-packages ; central package management https://learn.microsoft.com/nuget/consume-packages/central-package-management ; package source mapping https://learn.microsoft.com/nuget/consume-packages/package-source-mapping
- Spracklen et al., USENIX Security 2025 (package hallucinations): https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen
- OpenSSF Scorecard: https://scorecard.dev/ ; deps.dev: https://deps.dev/
- OSV-Scanner: https://google.github.io/osv-scanner/ (image scanning: https://google.github.io/osv-scanner/usage/scan-image) ; pip-audit: https://github.com/pypa/pip-audit
- uv export flags (`--no-emit-project`, `--no-emit-workspace`): https://docs.astral.sh/uv/reference/cli/#uv-export
- SLSA v1.2: https://slsa.dev/spec/v1.2/ ; GitHub artifact attestations: https://docs.github.com/actions/security-for-github-actions/using-artifact-attestations
- Xceed, Fluent Assertions FAQ: https://xceed.com/fluent-assertions-faq/ ; Jimmy Bogard, commercial editions: https://www.jimmybogard.com/automapper-and-mediatr-commercial-editions-launch-today/
