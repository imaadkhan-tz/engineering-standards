# What is enforced, and what is guidance

Prose instructions change what an agent does most of the time. Hooks, linters, type checkers and tests
change it every time. This page says, honestly, which is which.

The frame is from Birgitta Böckeler's "Harness engineering": **guides** steer the agent before it acts,
and **sensors** check the result after. Some of each are **computational** (deterministic) and some are
**inferential** (LLM-based, so probabilistic).

| | Computational (deterministic) | Inferential (probabilistic) |
|---|---|---|
| **Guides** (before acting) | `paths:` auto-loading of the Python and .NET packs; repo templates for ruff, pyright, analyzers | `core/CORE.md` (injected every session), the topic skills, the language references |
| **Sensors** (after acting) | the hooks below; your CI running the templates; squawk, oasdiff, gitleaks, import-linter, NetArchTest | `/standards:review` and its reviewer agents; `/standards:harden` |

## Hooks

All hooks are Python standard library only, and they fail open. If a hook crashes, or the tool it needs
is missing, it prints a notice and lets the work continue. Configure each one in
`.claude/engineering-standards.json` (see `docs/overlays.md` for the keys).

| Hook | Event | Default | What it does | Modes |
|---|---|---|---|---|
| `session_start` | SessionStart (startup, clear, compact) | on | Injects `core/CORE.md`, so the operating rules survive `/clear` and compaction | on, off |
| `post_edit_check` | after Edit/Write | on | Runs `ruff check`, `ruff format --check` and pyright (or mypy) on the edited Python file, plus any per-extension commands you configure. Failures go back to Claude, which fixes them | on, off |
| `scan_diff` | after Edit/Write | on | Scans only the lines just added for slop: swallowed errors, bare/broad excepts, unexplained `type: ignore`/`noqa`/`#pragma`, TODOs without tickets, history comments, secrets, `verify=False`, `shell=True`, `pickle`, missing HTTP timeouts, f-string logs, sync-over-async, `async void`, `new HttpClient()`, `throw ex;`. Findings are context for Claude, not a block | on, off |
| `guard_tests` | before Edit/Write on test files | ask | Detects edits that add skip/xfail/ignore markers, delete test cases, remove assertions or add assertions that cannot fail. `ask` needs a human's approval; `block` denies and tells Claude why | ask, block, off |
| `guard_destructive` | before Bash | ask | Force-push, `--no-verify`, `reset --hard`, `clean -f`, recursive forced delete (except build and cache directories), destructive SQL, `terraform destroy`, `kubectl delete`, direct database updates, `sudo`, `curl \| sh` | ask, block, off |
| `stop_gate` | Stop | off | When the working tree has changes, runs your `check` command before Claude may finish. On failure Claude keeps working with the output. A loop guard stops it after one retry cycle | on, off |

Why these defaults: the hooks that only give feedback are on. The ones that interrupt (asking a human)
cover the two things that should never happen silently: weakening a test, and an irreversible command.
The stop gate runs your whole check, which can take minutes, so you opt in once you know its cost.

## Recommended Claude Code permissions

The hooks catch destructive commands, but permissions decide what runs without a prompt at all. A sensible
starting point for `.claude/settings.json` in a service repository:

- **Deny:** `rm -rf`, `sudo`, `chmod 777`, piping downloads into a shell, force-push or hard reset of the
  default branch, reading real `.env` files and any folder holding customer data. Agents read `.env.example`
  and ask for values.
- **Ask:** every `git push`, merge, rebase, reset, clean, tag, branch delete and remote change; `gh` commands
  that write (PR create, merge, comment, review; issue edits; `gh api` with POST, PUT, PATCH or DELETE);
  `docker compose up` / `down`, `docker rm`; package installs and publishes (`pip install`, `uv add`,
  `dotnet nuget push`).
- **Allow:** read-only commands, builds, tests and the repository's `check` command.

Commit every hook script that a settings file references. A settings file that points at an uncommitted
script fails for everyone who clones the repository, and a failing hook is easy to stop noticing.

## What is guidance only

Everything in the skills that no tool can check. That includes scope discipline, design depth,
whether a test asserts behaviour rather than implementation, error classification, API evolution
choices, observability coverage and security reasoning. The reviewer agents raise the odds of catching
these, but they are probabilistic. Treat a clean review as evidence, not proof.

## Turning guidance into enforcement

When the same correction comes up twice, `/standards:learn` proposes the strongest form that fits, in
this order: a lint or analyzer rule, a test (including architecture tests), a hook, and only then a line
in CLAUDE.md. Prefer mechanisms over intentions.
