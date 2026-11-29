# What is enforced, and what is guidance

Prose instructions change what an agent does most of the time. Hooks, linters, type checkers and tests
change it every time. This page says, honestly, which is which.

The frame is from Birgitta Böckeler's "Harness engineering": **guides** steer the agent before it acts,
and **sensors** check the result after. Some of each are **computational** (deterministic) and some are
**inferential** (LLM-based, so probabilistic).

| | Computational (deterministic) | Inferential (probabilistic) |
|---|---|---|
| **Guides** (before acting) | `paths:` auto-loading of the Python and .NET packs; repo templates for ruff, pyright, analyzers | `core/CORE.md` (injected every session), the topic skills, the language references |
| **Sensors** (after acting) | the hooks below; your CI running the templates; squawk, oasdiff, gitleaks, import-linter, ArchUnitNET | `/standards:review` and its reviewer agents; `/standards:harden` |

## Hooks

All hooks are Python standard library only, and they fail open. If a hook gets malformed input or
crashes, it prints one line on stderr and lets the work continue (`ENGINEERING_STANDARDS_DEBUG=1` prints
the traceback); a missing tool is skipped silently. Configure each one in
`.claude/engineering-standards.json` (see `docs/overlays.md` for the keys).

| Hook | Event | Default | What it does | Modes |
|---|---|---|---|---|
| `session_start` | SessionStart (startup, resume, clear, compact) | on | Injects `core/CORE.md`, so the operating rules survive `/clear` and compaction (not on resume, which keeps them). Records HEAD and the dirty tree for `stop_gate`, and tells you about repo commands you have not approved | on, off |
| `post_edit_check` | after Edit/Write | on | Runs `ruff check`, `ruff format --check` and pyright on the edited Python file, plus mypy or basedpyright and per-extension commands once you approve them. Failures go back to Claude, which fixes them | on, off |
| `scan_diff` | after Edit/Write | on | Scans only the lines just added for slop: swallowed errors, bare/broad excepts, `type: ignore` in a pyright project, `pyright: ignore` without a rule and reason, blanket `noqa` or `noqa: CODE` without a reason, unexplained `#pragma`, TODOs without tickets, history comments, secrets (masked in the finding; `.env` files matched by name), `verify=False`, `shell=True`, `pickle`, missing or `None` HTTP timeouts, f-string logs, sync-over-async, `async void`, `new HttpClient()`, `throw ex;`. Findings are context for Claude, not a block | on, off |
| `guard_tests` | before Edit/Write on test files | ask | Detects edits that add skip/xfail/ignore markers, delete test cases, remove assertions, add assertions that cannot fail, or turn a comparison into a truthiness check (`== 201` into `assert r.status_code`). Deleting whole test cases from a file git does not track yet is allowed. `ask` needs a human's approval; `block` denies and tells Claude why | ask, block, off |
| `guard_destructive` | before Bash | ask | Checks each segment of the command (split at newlines, `;`, `&&`, `\|\|`, `\|`, `&`) for force-push, `--no-verify`, `reset --hard`, `clean -f`, recursive delete (except build and cache directories, and never through `..`), destructive SQL, `terraform destroy`, `kubectl delete`, direct database updates, `sudo`, `curl \| sh`. Always asks before approving repo commands | ask, block, off |
| `skill_router` | UserPromptSubmit; PostToolUse (Edit, MultiEdit, Write, Skill) | on | Adds one line of context naming the skills whose signals in `hooks/skill-rules.json` match the request (topic words in the prose, a few code patterns such as a blocking call inside `async def`), and the language pack on the first edit of a Python or .NET file. Each skill is named at most once per session and never after it is loaded. Context only; it never blocks | on, off |
| `stop_gate` | Stop | off | When the repository changed since the session started (commits included) and since the last passing run, runs your approved `check` command before Claude may finish. On failure Claude keeps working with the output; on its retry the check runs again, and if it still fails Claude may stop and you are told the work is not verified | on, off |

Why these defaults: the hooks that only give feedback are on. The ones that interrupt (asking a human)
cover the two things that should never happen silently: weakening a test, and an irreversible command.
The stop gate runs your whole check, which can take minutes, so you opt in once you know its cost.

`guard_destructive` adds a prompt on top of Claude Code's own Bash permissions. It is not a sandbox: a
command can always be written in a form no pattern list recognises, so keep the permissions below too.

## Approving repository commands

`.claude/engineering-standards.json` is part of the repository, so a clone, a pull or one edit by Claude
can change it. Anything in it that names a command is therefore repository code: `post_edit_commands`, a
`python_type_checker` other than `pyright` (mypy also imports the plugins your mypy config names), and
`check` while `stop_gate` is on. The hooks run those only after you approve the exact set:

1. Read the commands. `/standards:doctor` lists them, and so does
   `python3 "<plugin>/hooks/scripts/approve.py" "<repo>"`.
2. Approve with `/standards:doctor --approve`, or in a terminal with `approve.py --approve "<repo>"`.
   A SHA-256 of those commands is stored in `~/.claude/engineering-standards/approved.json`, outside the
   repository. `approve.py --revoke` withdraws it.

Until then the hooks skip those commands and say so once per session; the plugin's built-in checks (ruff,
pyright) still run. Any change to the commands needs a new approval; changing a hook's mode does not.
`guard_destructive` asks a human before an approval runs through Claude's Bash tool, whatever its mode.

Commands run without a shell. A `check` or `post_edit_commands` string is split into words like a shell
would, but `&&`, `|`, redirections and `$VAR` are refused with a message; write `["sh", "-c", "a && b"]`
if a shell is what you want, so the approval shows it.

`post_edit_check` prefers the checkout's `.venv/bin` and `node_modules/.bin` over the PATH without an
approval. Those directories hold what you installed, and building them already ran the project's own code.
If git tracks either directory, it arrived with the checkout and is ignored; outside a git work tree, only
the PATH is used.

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
