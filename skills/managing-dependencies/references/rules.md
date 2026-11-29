# Dependency and supply-chain rules: full entries

Last verified: 2026-11-29. Assumes uv 0.9.17+ (relative `exclude-newer`), .NET 10 SDK (NuGet 7), GitHub Actions,
OWASP Top 10:2025 A03, SLSA 1.2.

## Contents
- DEP-1 Justify and verify every new dependency
- DEP-2 Hash-verified lockfiles, locked installs in CI
- DEP-3 Cooldowns with a security fast path
- DEP-4 GitHub Actions: SHAs, permissions, triggers
- DEP-5 Dev tools locked
- DEP-6 Trusted Publishing, SBOM, provenance
- DEP-7 Vulnerability audit gates CI
- DEP-8 Licence checks on upgrade
- DEP-9 Version constraints by role

---

### DEP-1 · MUST · Justify every new dependency; prefer the stdlib and existing packages; verify it exists, is maintained and is licensed
**Why:** Code models invent package names. In a USENIX Security 2025 study of 16 models, about a fifth of
recommended packages didn't exist (205,474 unique invented names), and many invented names recurred across repeated
prompts, which is what makes registering them ("slopsquatting") worthwhile for attackers. Separately, each real
dependency adds maintainers, transitive packages and a release stream you now trust with production privileges.

**Bad / good:**
```text
Bad:  uv add python-dateutil-parser        # plausible, unverified, and the stdlib already parses ISO 8601
Good: datetime.fromisoformat(value)        # Python 3.11+ accepts most ISO 8601 forms; zoneinfo for zones
Good, when a package is warranted, the PR says:
  Need: parse RFC 5545 recurrence rules; stdlib has none; no existing dep covers it.
  Package: python-dateutil 2.9.x, PyPI since 2011, repo github.com/dateutil/dateutil, Apache-2.0/BSD,
  last release <date>, Scorecard <score>, no new transitive deps.
```
Verify on the registry, not from memory: `https://pypi.org/project/<name>/` (or the JSON API), `https://www.nuget.org/packages/<id>`,
deps.dev for Scorecard, licence and dependents. Red flags: first release within weeks, no repository link, a repository
that doesn't mention the package, a name one edit away from a popular package, install-time scripts.

**Enforced by:** review; `security-reviewer` agent (typo-like names); lockfile diff review.

**Doesn't apply when:** the package is already in the lockfile as a transitive dependency and you're promoting it to
direct. Still pin it and record why.

**Source:** Spracklen et al., "We Have a Package for You! A Comprehensive Analysis of Package Hallucinations by Code
Generating LLMs", USENIX Security 2025, https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen ;
OpenSSF Scorecard, https://scorecard.dev/ ; OWASP Top 10:2025 A03, https://owasp.org/Top10/2025/

---

### DEP-2 · MUST · Install from a hash-verified lockfile, with CI failing when the lock is out of date
**Why:** Without a lock, two builds of the same commit can install different code; a compromised release lands in the
next build automatically. Without `--locked`, CI quietly re-resolves when the manifest and lock disagree, so the
reviewed lockfile isn't what ran.

**Bad / good:**
```yaml
# Bad
- run: pip install -r requirements.txt     # unpinned or unhashed
- run: uv sync                              # re-locks silently if pyproject changed

# Good
- run: uv sync --locked                     # fail if uv.lock doesn't match pyproject.toml
- run: dotnet restore --locked-mode         # fail if packages.lock.json doesn't match
```
```xml
<!-- Application projects (or Directory.Build.props): generate and commit packages.lock.json -->
<PropertyGroup>
  <RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
  <RestoreLockedMode Condition="'$(CI)' == 'true'">true</RestoreLockedMode>
</PropertyGroup>
```
`uv.lock` records a SHA-256 for each distribution; `packages.lock.json` records a content hash per package. Docker
builds use the same lock (`uv sync --locked --no-dev`), never a fresh `pip install`. For pip-only environments,
`uv export --format requirements.txt` produces a hashed file for `pip install --require-hashes`.

**Enforced by:** CI flags (`--locked`, `--locked-mode`); review of any manifest change without its lockfile.

**Doesn't apply when:** NuGet libraries: Microsoft's guidance is not to commit a lock file for a library, because it
doesn't affect consumers. Lock the applications and test projects that build them.

**Source:** uv docs, "Locking and syncing", https://docs.astral.sh/uv/concepts/projects/sync/ ; NuGet docs, "Locking
dependencies", https://learn.microsoft.com/nuget/consume-packages/package-references-in-project-files#locking-dependencies

---

### DEP-3 · SHOULD · Apply a cooldown to non-security updates, with a written path for urgent security fixes
**Why:** Compromised releases (stolen maintainer tokens, hijacked packages) are usually detected and yanked within
hours to days. A cooldown of a few days means you never install them. The cost is delayed fixes, so security updates
need an explicit bypass.

**Bad / good:**
```toml
# pyproject.toml (project level, so every machine and CI computes the same cutoff)
[tool.uv]
exclude-newer = "7 days"              # or ISO 8601 "P7D"; needs uv 0.9.17 or later
# Security fix inside the window: override one package, with a dated comment.
exclude-newer-package = { cryptography = false }   # CVE-2026-XXXX, remove after 2026-12-15
```
```yaml
# .github/dependabot.yml
updates:
  - package-ecosystem: "nuget"
    directory: "/"
    schedule: { interval: "weekly" }
    cooldown: { default-days: 7, semver-major-days: 14 }   # not applied to security updates
```
```json
// renovate.json: vulnerability-fix PRs default to minimumReleaseAge null, so they skip the wait
{ "minimumReleaseAge": "7 days", "internalChecksFilter": "strict" }
```
Note the interaction: a uv `exclude-newer` cooldown applies to resolution itself, so a Renovate or Dependabot security
PR that needs a version inside the window fails to lock until you add the `exclude-newer-package` override. Put the
setting in the project's `pyproject.toml`, not a user-level `uv.toml`: uv records the span in `uv.lock`, and a mismatch
between machines makes `uv lock --check` and `uv sync --locked` fail.

**Enforced by:** zizmor `dependabot-cooldown`; review of `pyproject.toml`, `dependabot.yml`, `renovate.json`.

**Doesn't apply when:** a fix for an actively exploited vulnerability, or your own internal packages released from a
pipeline you control (exempt them with `exclude-newer-package = { yourpkg = false }`).

**Source:** uv docs, "Dependency cooldowns", https://docs.astral.sh/uv/concepts/resolution/#dependency-cooldowns ;
uv 0.9.17 changelog ("Add support for relative durations in `exclude-newer`"), https://github.com/astral-sh/uv/blob/main/changelogs/0.9.x.md ;
Dependabot options reference, `cooldown`, https://docs.github.com/code-security/dependabot/working-with-dependabot/dependabot-options-reference ;
Renovate `minimumReleaseAge`, https://docs.renovatebot.com/configuration-options/#minimumreleaseage ; Andrew Nesbitt,
"Package managers need to cool down", https://nesbitt.io/2026/03/04/package-managers-need-to-cool-down

---

### DEP-4 · MUST · Pin GitHub Actions to full commit SHAs, grant minimal permissions, and never run untrusted code with secrets
**Why:** A tag is a mutable pointer. In March 2025 (CVE-2025-30066) the tags of `tj-actions/changed-files` were moved
to a commit that printed CI secrets into workflow logs, affecting every workflow that referenced it by tag. A default
`GITHUB_TOKEN` with write access turns any compromised step into a repository compromise. `pull_request_target` runs
with secrets and a write token in the context of the base repository, so checking out and building the fork's code
there hands both to the fork author.

**Bad / good:**
```yaml
# Bad
on: pull_request_target
permissions: write-all
steps:
  - uses: actions/checkout@v4
    with: { ref: "${{ github.event.pull_request.head.sha }}" }
  - run: echo "${{ github.event.pull_request.title }}"     # script injection
  - uses: tj-actions/changed-files@v45

# Good
on: pull_request
permissions: { contents: read }
steps:
  - uses: actions/checkout@<full-40-character-commit-sha>  # v4.x.y, kept current by Dependabot
    with: { persist-credentials: false }
  - env: { TITLE: "${{ github.event.pull_request.title }}" }
    run: echo "$TITLE"
```
Let Dependabot or Renovate update the SHAs (they keep the version comment current). Organisation admins can enforce SHA
pinning in the allowed-actions policy (available since August 2025). More in [ci-hardening.md](ci-hardening.md).

**Enforced by:** zizmor `unpinned-uses`, `excessive-permissions`, `dangerous-triggers`, `template-injection`,
`artipacked`; GitHub's SHA-pinning policy; OpenSSF Scorecard `Pinned-Dependencies` and `Token-Permissions` checks.

**Doesn't apply when:** first-party actions in the same repository (`uses: ./.github/actions/x`), which are pinned by
the commit being built.

**Source:** GitHub, "Security hardening for GitHub Actions",
https://docs.github.com/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions ;
CISA alert on CVE-2025-30066, https://www.cisa.gov/news-events/alerts/2025/03/18/supply-chain-compromise-third-party-tj-actionschanged-files-cve-2025-30066-and-reviewdogaction ;
GitHub changelog, SHA pinning policy, https://github.blog/changelog/2025-08-15-github-actions-policy-now-supports-blocking-and-sha-pinning-actions/

---

### DEP-5 · SHOULD · Lock dev and CI tools in dependency groups or pinned tool manifests
**Why:** `pip install ruff pytest` in CI, or `uvx ruff` with no version, means a new release of a linter can break the
build or change behaviour between two runs of the same commit, and a compromised tool runs with CI secrets.

**Bad / good:**
```yaml
- run: pip install ruff pyright pytest      # Bad: floating, unlocked
```
```toml
# Good: PEP 735 dependency groups, resolved into uv.lock with everything else.
[dependency-groups]
dev = ["pytest>=8.3", "ruff>=0.17", "pyright>=1.1.400"]
```
```bash
uv sync --locked              # installs the dev group by default
uv run ruff check .           # the locked version
uv sync --locked --no-dev     # production images
```
.NET tools: a `.config/dotnet-tools.json` manifest with exact versions, restored with `dotnet tool restore`.

**Enforced by:** review of CI files; `post_edit_check` hook uses the project's locked tools.

**Doesn't apply when:** one-off local commands (`uvx` for a tool you run once). A standalone tool that never imports
your code, such as pip-audit or zizmor, may run in CI as `uvx tool@X.Y.Z` with an exact version; a bare `uvx tool` stays
out of CI and committed scripts.

**Source:** PEP 735, https://peps.python.org/pep-0735/ ; uv docs, "Managing dependencies" (dependency groups),
https://docs.astral.sh/uv/concepts/projects/dependencies/ ; .NET local tools,
https://learn.microsoft.com/dotnet/core/tools/local-tools-how-to-use

---

### DEP-6 · SHOULD · Publish with Trusted Publishing, and ship an SBOM and provenance with every release artifact
**Why:** A long-lived registry token in CI secrets is the credential that attackers steal to publish malicious versions
under your name. An SBOM lets consumers (and you, during the next incident) answer "are we affected?" in minutes.
Provenance ties an artifact to the source commit and workflow that built it.

**Bad / good:** Bad: `PYPI_TOKEN` / `NUGET_API_KEY` repository secrets; images and wheels with no record of what's inside.
Good:
```yaml
permissions: { id-token: write, contents: read, attestations: write }
steps:
  - run: uv build
  - uses: pypa/gh-action-pypi-publish@<sha>     # OIDC Trusted Publishing; uploads PEP 740 attestations
  - run: uv export --format cyclonedx1.5 --frozen --output-file sbom.cdx.json
  - uses: actions/attest-build-provenance@<sha>
    with: { subject-path: "dist/*" }
```
NuGet: nuget.org supports Trusted Publishing through `NuGet/login` exchanging the GitHub OIDC token for a short-lived key.
Containers: build once, push by digest, sign (cosign) and attach provenance; deploy the digest, not a tag.

**Enforced by:** zizmor `use-trusted-publishing`; release checklist.

**Doesn't apply when:** internal applications that publish nothing. SBOMs for deployed images still pay off in incident response.

**Source:** PyPI, "Trusted Publishers", https://docs.pypi.org/trusted-publishers/ ; PEP 740, https://peps.python.org/pep-0740/ ;
nuget.org Trusted Publishing, https://learn.microsoft.com/nuget/nuget-org/trusted-publishing ; SLSA v1.2,
https://slsa.dev/spec/v1.2/ ; uv docs, "Exporting a lockfile" (CycloneDX), https://docs.astral.sh/uv/concepts/projects/export/

---

### DEP-7 · MUST · Gate CI on a vulnerability audit of the locked dependency set
**Why:** Vulnerabilities are disclosed against versions you already run. Without an audit in CI, the first notice is an
incident or a customer's scanner.

**Bad / good:**
```yaml
# Python: audit exactly what uv.lock pins. Leave the project itself out: `-e .` has no hash, and with
# --disable-pip that fails every run of a packaged project.
- run: >-
    uv export --format requirements.txt --frozen --no-emit-project --no-emit-workspace
    --output-file "$RUNNER_TEMP/req.txt"
- run: uvx pip-audit@2.10.1 -r "$RUNNER_TEMP/req.txt" --disable-pip --strict   # pinned (DEP-5)
# or: osv-scanner scan source --lockfile uv.lock
```
```xml
<!-- .NET 10 SDK audits direct and transitive packages for net10.0 targets; make high and critical fail the build. -->
<PropertyGroup>
  <NuGetAudit>true</NuGetAudit>
  <NuGetAuditMode>all</NuGetAuditMode>
  <WarningsAsErrors>$(WarningsAsErrors);NU1903;NU1904</WarningsAsErrors>
</PropertyGroup>
```
A bare `pip-audit` with no `-r` audits whatever environment it runs in, which under `uvx` is pip-audit's own, so it
reports "No known vulnerabilities" whatever the project pins. Prove the gate once: pin a known-vulnerable version (for
example `requests==2.19.0`) on a branch and watch the job fail. Scan built images too (`osv-scanner scan image`): they
carry OS packages the lockfile never lists. Record image exceptions the same way as package ones.
Exceptions are explicit, reasoned and dated: `pip-audit --ignore-vuln GHSA-xxxx` with a comment naming why the code path
is unreachable and when to revisit; for NuGet, `<NuGetAuditSuppress Include="https://github.com/advisories/GHSA-..." />`.

**Enforced by:** pip-audit / osv-scanner exit codes; NuGet NU1901 to NU1904 as errors.

**Doesn't apply when:** n/a for deployed code. Scheduled audits on the default branch catch advisories published after merge.

**Source:** pip-audit, https://github.com/pypa/pip-audit ; OSV-Scanner supported lockfiles,
https://google.github.io/osv-scanner/supported-languages-and-lockfiles/ ; NuGet, "Auditing package dependencies for
security vulnerabilities", https://learn.microsoft.com/nuget/concepts/auditing-packages

---

### DEP-8 · SHOULD · Re-check the licence on every major upgrade and new dependency
**Why:** Licences change in ordinary version bumps. FluentAssertions 8 (January 2025) moved to a paid commercial licence
for commercial use; AutoMapper 15 and MediatR 13 (July 2025) moved to a dual commercial licence with a free tier below a
revenue threshold. An automated "bump major version" PR merged on green builds changes your legal position silently.

**Bad / good:** Bad: merging `FluentAssertions 7.x -> 8.x` because tests pass. Good: the PR states the licence of the new
version; anything outside the project's allow-list (for example MIT, Apache-2.0, BSD, ISC, MPL-2.0) needs a decision, and
the alternative is named (stay on the last permissive major, or switch: Shouldly or plain xUnit asserts; hand-written
mapping; a small in-house dispatcher).

**Enforced by:** licence scanning in CI (for example `pip-licenses` or deps.dev data for Python, `nuget-license`
or the SBOM's licence fields for .NET); review of major bumps.

**Doesn't apply when:** the organisation has bought the licence. Record that in the repo so the next reviewer doesn't re-ask.

**Source:** Xceed, Fluent Assertions licensing FAQ, https://xceed.com/fluent-assertions-faq/ ; Jimmy Bogard, "AutoMapper and
MediatR Commercial Editions Launch Today" (2 July 2025), https://www.jimmybogard.com/automapper-and-mediatr-commercial-editions-launch-today/

---

### DEP-9 · SHOULD · Constrain versions by role: libraries declare compatible ranges, applications lock exact versions
**Why:** A library that pins `requests==2.31.0` or caps `<3` without a known incompatibility forces resolution conflicts on
every consumer and blocks their security upgrades. An application that relies on ranges without a lock gets a different
build every day. The two failures pull in opposite directions, so the rule depends on what you publish.

**Bad / good:**
```toml
# Library (published to an index): lower bound for features you use; upper cap only for a known break.
dependencies = ["httpx>=0.27", "somelib>=2.7,<3"]   # <3 only because 3.0 removed an API we call (link the changelog)

# Application: ranges in pyproject are fine; the lockfile holds exact versions and is what deploys.
dependencies = ["fastapi>=0.115", "sqlalchemy>=2.0"]
```
.NET: applications use central package management (`Directory.Packages.props`) with exact versions and lock files;
libraries use minimum versions (NuGet's default `Version="1.2.3"` means `>= 1.2.3`) and avoid floating ranges.

**Enforced by:** review.

**Doesn't apply when:** a library has a tested incompatibility with the next major. Cap it, and say which version broke what.

**Source:** Henry Schreiner, "Should You Use Upper Bound Version Constraints?", https://iscinumpy.dev/post/bound-version-constraints/ ;
Hynek Schlawack, "Semantic Versioning Will Not Save You", https://hynek.me/articles/semver-will-not-save-you/ ;
NuGet, "Package versioning", https://learn.microsoft.com/nuget/concepts/package-versioning
