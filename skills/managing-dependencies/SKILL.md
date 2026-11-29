---
name: managing-dependencies
description: Use when adding, removing or upgrading a package, editing pyproject.toml, uv.lock, requirements files, .csproj package references, Directory.Packages.props, NuGet config or lock files, configuring Dependabot or Renovate, publishing a package, or editing CI workflow files.
---

# Managing dependencies

Every dependency is code you run with your service's privileges, written by people you haven't met,
that changes when they decide. Agents add packages more casually than any engineer would: a library
for something the standard library does, a name that sounds right but was never published (or was
published last week by someone who noticed models invent it), a version range that floats. CI then
installs whatever resolves today. The aim is that every dependency is chosen on purpose, verified to
be what it claims, installed byte-for-byte from a reviewed lockfile, updated deliberately, and that the
pipeline building it can't be turned against you.

## When to use
- Adding a package, or about to write `uv add`, `pip install`, `dotnet add package`, or a new import of a third-party module.
- Upgrading or removing packages; reviewing a Dependabot or Renovate PR; resolving a lockfile conflict.
- Editing `pyproject.toml` dependency sections, `uv.lock`, `requirements*.txt`, `.csproj` `PackageReference`,
  `Directory.Packages.props`, `nuget.config` or `packages.lock.json`.
- Editing `.github/workflows/*`, adding a third-party action, or changing workflow triggers or permissions.
- Publishing a package or container image.

## When not to use
- Choosing an architecture or framework for a new service: use `designing-modules` or `/standards:design`; come back here when a package is picked.
- Runtime handling of a dependency's failures (timeouts, retries): `building-reliable-services`.

## Process
1. **Try not to add it.** Check the standard library, the packages already in the lockfile, and the
   repo's own helpers for the capability. Done when you can name what they lack, in one sentence, or you
   have used them instead.
2. **Verify the candidate.** Confirm the exact name exists on the registry and is the project you mean
   (repository link, maintainers, download history, first release date), then check maintenance,
   licence and OpenSSF Scorecard, and look at its transitive dependencies. Done when the checks are written
   in the PR description. See [references/supply-chain.md](references/supply-chain.md).
3. **Add it through the tool, with a sane constraint.** `uv add 'pkg>=X.Y'` (applications get exact
   versions from the lock; libraries keep lower bounds and avoid tight caps), `dotnet add package` with
   central package management. Dev-only tools go in a dependency group. Done when the manifest and lockfile
   both changed in the same commit, and nothing else did.
4. **Read the lockfile diff.** New transitive packages, unexpected major jumps, new install-time hooks or
   native builds. Done when every new package in the lock diff is accounted for.
5. **Keep CI locked and scanned.** CI installs only from the lockfile (`uv sync --locked`, `dotnet restore
   --locked-mode`) and runs a vulnerability audit that fails the build. Done when both steps exist and pass.
6. **Harden any workflow you touch.** Actions pinned to full commit SHAs, `permissions:` minimal per job,
   no untrusted code run with secrets. Done when `zizmor` (or a manual check against
   [references/ci-hardening.md](references/ci-hardening.md)) shows no findings on the changed workflow.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- DEP-1: Justify every new dependency, prefer the standard library and existing packages, and verify that it exists, is maintained and is licensed.
- DEP-2: Install from a hash-verified lockfile, with CI failing when the lock is out of date.
- DEP-4: Pin GitHub Actions to full commit SHAs, grant minimal `permissions:`, and never run untrusted code with secrets.
- DEP-7: Gate CI on a vulnerability audit of the locked dependency set.
- DEP-3: Apply a cooldown to non-security updates, with a written path for urgent security fixes.
- DEP-5: Lock dev and CI tools in dependency groups or pinned tool manifests, not floating installs.
- DEP-8: Re-check the licence on every major upgrade and new dependency.
- DEP-9: Constrain versions by role: libraries declare compatible ranges, applications lock exact versions.
- DEP-6: Publish with Trusted Publishing, and ship an SBOM and build provenance with every release artifact.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "It's a tiny package, it saves twenty lines." | It adds a maintainer, a release stream and an attack surface for the life of the service. Write the twenty lines. |
| "I know this package." | Models confidently recall packages that don't exist; attackers register those names. Check the registry, not memory. |
| "It installed fine, so it exists." | Existing is the problem with a slopsquatted name. Check who published it, when, and what repository it links. |
| "The lockfile is noise, I'll regenerate it." | The lockfile is the reviewed artifact. Regenerating it pulls in every update released since, unreviewed. |
| "Pinning to `@v4` is pinning." | Tags move. In March 2025 the `tj-actions/changed-files` tags were repointed to code that dumped CI secrets into logs. |
| "Latest is most secure." | Most malicious releases are caught within days. A short cooldown skips them; security fixes take the fast path. |
| "The audit failure is in a transitive dependency, not ours." | You ship it. Upgrade, override or document why the vulnerable code path is unreachable, with an expiry date. |
| "`pull_request_target` is needed so forks can see secrets." | That is exactly the attack. Split into an unprivileged build and a privileged follow-up that doesn't run fork code. |
| "Licence is legal's problem." | FluentAssertions 8, MediatR 13 and AutoMapper 15 changed licence in a routine version bump. Whoever merges the bump owns noticing. |

## Red flags
- A new import or `uv add` / `pip install` / `dotnet add package` with no sentence on why the stdlib or an existing package won't do.
- A package name that's a near-miss of a popular one, has no repository link, or was first published days ago.
- `pip install` in CI or a Dockerfile without a lock or `--require-hashes`; `uv sync` without `--locked` or `--frozen` in CI.
- `pyproject.toml` changed without `uv.lock` (or the reverse); a lockfile diff far larger than the change explains.
- `Version="*"`, `4.*` or no version in `PackageReference`; `RestorePackagesWithLockFile` absent on an application.
- `uses: org/action@v3`, `@main` or `@latest`; Docker images by tag in CI without a digest.
- `permissions: write-all` or no `permissions:` key; `pull_request_target` or `workflow_run` with `actions/checkout` of the PR head.
- `${{ github.event.pull_request.title }}` (or any event field) interpolated into a `run:` script.
- `NUGET_API_KEY` or `PYPI_TOKEN` stored as a long-lived secret.
- `ignore-vulns` / `NoWarn NU1903` with no reason and no expiry.
- `pip-audit` with no `-r` (it audits its own environment), or `uv export` piped to `pip-audit --disable-pip` without `--no-emit-project` (the hashless `-e .` fails every run).
- A major version bump of FluentAssertions, MediatR, AutoMapper or any package whose licence you haven't re-read.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "We need this package." | One sentence naming what the stdlib and existing deps lack, in the PR. | "It's popular." |
| "The package is legitimate." | Registry page facts: repository link, maintainers, first release, recent releases, licence; Scorecard result. | It installed. |
| "Builds are reproducible." | CI log showing `uv sync --locked` or `dotnet restore --locked-mode` succeeding. | A lockfile exists in the repo. |
| "No known vulnerabilities." | `pip-audit` / `osv-scanner` / NuGetAudit output from this run, clean or with documented exceptions. | Dependabot hasn't opened a PR. |
| "The workflow is safe." | `zizmor` output on the changed workflow; every `uses:` a 40-character SHA. | It runs green. |
| "The licence is fine." | The licence text or SPDX id of the exact version being added, checked against the project's policy. | The licence of an older version. |

## References
- [references/rules.md](references/rules.md): full rule entries with examples and exceptions. Open when applying or reviewing a rule.
- [references/supply-chain.md](references/supply-chain.md): vetting a package, lockfiles and hashes, cooldowns, auditing, dependency confusion, licences, SBOM and provenance, with uv and NuGet commands. Open when adding, upgrading or publishing a package.
- [references/ci-hardening.md](references/ci-hardening.md): GitHub Actions pinning, permissions, dangerous triggers, script injection, OIDC and runner hygiene. Open when editing any workflow file.
