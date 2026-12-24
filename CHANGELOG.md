# Changelog

All notable changes to this plugin. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

## [0.4.1] - 2026-12-24

### Fixed
- `guard_destructive` asked about deletes inside a temp folder on macOS, where `/tmp` resolves to
  `/private/tmp` and `$TMPDIR` to `/var/folders/<xx>/<id>/T`. Both now pass as `/tmp/<name>` already did.
- `guard_destructive` asked about `S=/tmp/x; rm -rf $S` because it did not look at what `S` holds. It now
  follows a variable the command itself sets to a literal path. It still asks when the assignment might not
  have run in that shell (after `cd x &&` in an earlier chain, in an `if`, a subshell or a here-document) or
  when the name is set any other way.

## [0.4.0] - 2026-11-30

Hook and settings gaps found by comparing the plugin with the aitmpl.com (Claude Code Templates) catalog.

### Added
- `guard_agents` hook (block by default): enforces the write limits the agent files state, which Claude
  Code does not apply to plugin agents (it ignores their `hooks` and `permissionMode` frontmatter). Keyed on
  the `agent_type` field: the reviewers may not write inside any git work tree; `adversarial-tester` may
  write test files only; `test-auditor` may copy test files into its own throwaway worktree for revert
  checks. The main conversation and other plugins' agents are not affected.
- `subagent_start` hook (on by default): adds the four invariants from `core/CORE.md` to subagents that
  can write (general-purpose, custom agents, `adversarial-tester`). Until now they reached only the main
  conversation.
- `templates/claude/settings.json`: a permissions block for `.claude/settings.json` (secrets and `sudo`
  denied; pushes, merges, `rm -rf`, writing `gh` calls and package installs asked; the test and lint loop
  allowed), with a README per rule. `/standards:setup` offers it; `make check` validates its rules.

### Changed
- `guard_destructive` also runs on the PowerShell tool, which Claude Code uses on Windows without Git
  Bash. It checks `Remove-Item -Recurse` and its aliases, `rd /s`, `iwr | iex`, elevation and disk cmdlets.
- The recommended permissions in `docs/enforcement.md` move `rm -rf` from deny to ask: a deny cannot be
  undone by an allow rule, so it would also stop `rm -rf dist`.

### Fixed
- `guard_destructive` let these through without a prompt: `git push origin +main`, `git push -uf`,
  `git -C dir push -f`, `find … -delete`, `find … -exec rm`, and `xargs rm`.
- `finding-validator` writes a throwaway test outside the repository, as the hook now requires; the old
  wording ("outside the repo's test tree") allowed the repository root.

## [0.3.1] - 2026-11-29

### Changed
- OBS-6: log a provider's enumerated error code (OAuth `error`), never its free-text `error_description`,
  `message` or `detail`, even capped or masked. The instrumenting-code red flags and the eval grader say so.

### Fixed
- `skill_router` no longer reads "was charged" as a payments task, which had crowded out `verifying-work`;
  that case now loads its skill in 3 of 3 runs.

## [0.3.0] - 2026-11-29

### Added
- `skill_router` hook (on by default): names the skills that match the user's request, from the signals in
  `hooks/skill-rules.json`, and the language pack on the first edit of a Python or .NET file. Each skill is
  named once per session and never after it is loaded. In the 0.2.0 evals the model never loaded its
  skill in 8 of 19 cases, even with descriptions that matched.

### Changed
- The core tells Claude to load every matching skill before writing code, including on routine tasks.

## [0.2.0] - 2026-11-29

Fixes from three external reviews, each finding checked against the code and reproduced where possible.

### Security
- Commands from a repository's `.claude/engineering-standards.json` (`check`, `post_edit_commands`, a
  non-default type checker) run only after the user approves that exact config with
  `/standards:doctor --approve`. Approvals live outside the repository. No hook uses a shell any more.
- `guard_destructive` splits compound commands (newlines, pipes, `&&`, `;`), rejects `..` in safe-delete
  targets, and catches quoted or schema-qualified `DELETE`, `sudo` on any line and `rm -r`/`-Rf`.
- `guard_tests` flags assertions weakened from a comparison to a truthiness check.
- `scan_diff` masks secrets in its messages, scans `.env` files, recommends `pyright: ignore[rule]`
  and flags `noqa` without a reason and `timeout=None`.

### Fixed
- Column rename recipe: the old column is made nullable before the app stops writing it, the backfill
  copies divergent rows, and the trigger compares against `OLD`. Verified on PostgreSQL 16.
- `/standards:review`, `/standards:harden` and every reviewer agent include untracked files and review
  a PR in a worktree at its head commit, not the local tree.
- CI dependency audit (template and DEP-7 recipes) audits the exported lockfile with a pinned pip-audit.
- `stop_gate` re-runs the check on retry and compares against the state at session start, so a commit
  no longer skips it.
- Idempotency (lease fencing, stored headers, byte-exact replay), outbox ordering and transaction
  scope, SSRF deadline and IPv4-embedded IPv6 addresses, graceful shutdown budgets, OpenTelemetry
  sampling, structlog tracebacks, CONC-5 worker, metrics outcome, SingleFlight cancellation, PY-19
  env validation, Hypothesis CI database, .NET background-service exception filter, and about 40
  smaller example and version-fact corrections (bcrypt 5, JWT `nbf`, devirtualization, ETag, PEP 686).
- Eval graders require the exact skill, drop stale "user-only command" and tool-order text, and reject
  xfail and deprecated pydantic config.

### Added
- `make snippets`: anchored code examples in the references are executed by tests (118 tests).
- Validator checks: non-empty linked sources (or an explicit house-policy label), Bad / good entries,
  real verification dates, snippet anchors with tests, existing rule IDs and current ranges, grader
  consistency, template drift (`.editorconfig` diagnostics, import-linter modules) and banned phrases.
- New rules: DATA-13 read-your-writes and replica routing, DATA-14 deletes reach every copy,
  SEC-14 browser sessions (cookies, CSRF, PKCE), NET-23 System.Text.Json strictness.
- `make evals` grants the tools the cases need (`--allow-tools Write Edit Bash Agent`), keeps the report local and
  writes `evals/results/latest.json`. Fixed two regex graders that failed correct answers and clarified one judge.
- Eval cases: `handling-errors-digest-prefs`; `harden-reports-not-fixes` replaces
  `harden-drops-passing-tests` (passing probes may now be kept as regression tests).

## [0.1.0] - 2026-11-28

### Added
- Always-on core (`core/CORE.md`) with four invariants, injected at session start, clear and compaction.
- Topic skills: verifying-work, debugging, writing-tests, designing-modules, designing-apis,
  evolving-schemas, handling-errors, securing-boundaries, managing-dependencies,
  building-reliable-services, instrumenting-code, writing-concurrent-code, optimizing-performance.
- Language packs: python-standards and dotnet-standards, loaded by file path.
- Commands: grill, design, spec, adr, harden, review, setup, doctor, audit-claude-md, learn, help.
- Reviewer agents: standards-reviewer, spec-reviewer, finding-validator, silent-failure-hunter,
  security-reviewer, data-reviewer, test-auditor, adversarial-tester.
- Hooks: session_start, post_edit_check, scan_diff, guard_tests, guard_destructive, stop_gate.
- Repository templates for Python and .NET, CI workflows, pre-commit and a PR template.
- Repository validator, rule index generator, hook tests and eval cases.
