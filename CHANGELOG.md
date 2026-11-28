# Changelog

All notable changes to this plugin. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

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
