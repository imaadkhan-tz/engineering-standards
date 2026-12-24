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
| `guard_destructive` | before Bash and PowerShell | ask | Checks each segment of the command (split at newlines, `;`, `&&`, `\|\|`, `\|`, `&`) for force-push (`--force`, `-f` in combined flags such as `-uf`, a `+refspec`, `--mirror`, deletes; `--force-with-lease` passes), `--no-verify`, `reset --hard`, `clean -f`, recursive delete (except build and cache directories and paths inside a temp folder, also through a variable the same command sets to a literal path; never through `..`), `find -delete` or `-exec rm` (except caches such as `__pycache__`), `xargs rm`, destructive SQL, `terraform destroy`, `kubectl delete`, direct database updates, `sudo`, `curl \| sh`. Git rules see through global options (`git -C dir push -f`). In PowerShell it also checks `Remove-Item -Recurse` and its aliases, `rd /s`, `iwr \| iex`, `Start-Process -Verb RunAs` and disk cmdlets. Always asks before approving repo commands | ask, block, off |
| `guard_agents` | before Edit/Write/NotebookEdit, Bash and PowerShell, inside the plugin's own subagents | block | Enforces the write limits the agent files state, because Claude Code ignores `hooks` and `permissionMode` in a plugin agent's frontmatter. Reviewers (`security-reviewer`, `test-auditor` and the rest) may not write inside any git work tree: no file edits, redirections, `sed -i`, `rm`, `mv`, formatters, `uv add`, `dotnet add package`, or git commands that change the repository. `adversarial-tester` may write test files only (`tests/`, `test_*.py`, .NET test projects). `test-auditor` may copy test files into its own throwaway worktree under the temp directory for a revert check. Writes outside every git work tree are allowed. Keyed on the `agent_type` Claude Code sends, so the main conversation and other plugins' agents are never affected | ask, block, off |
| `subagent_start` | SubagentStart | on | Adds the four invariants from `core/CORE.md`, and a line asking for the commands run and their output, to subagents that can write: general-purpose, custom agents, other plugins' agents and `adversarial-tester`. Skips Explore, Plan and the plugin's read-only reviewers. Context only; a SubagentStart hook cannot block | on, off |
| `skill_router` | UserPromptSubmit; PostToolUse (Edit, MultiEdit, Write, Skill) | on | Adds one line of context naming the skills whose signals in `hooks/skill-rules.json` match the request (topic words in the prose, a few code patterns such as a blocking call inside `async def`), and the language pack on the first edit of a Python or .NET file. Each skill is named at most once per session and never after it is loaded. Context only; it never blocks | on, off |
| `stop_gate` | Stop | off | When the repository changed since the session started (commits included) and since the last passing run, runs your approved `check` command before Claude may finish. On failure Claude keeps working with the output; on its retry the check runs again, and if it still fails Claude may stop and you are told the work is not verified | on, off |

Why these defaults: the hooks that only give feedback are on. The ones that interrupt (asking a human)
cover the two things that should never happen silently: weakening a test, and an irreversible command.
`guard_agents` blocks without asking because it binds only the plugin's own subagents, and the answer to
"may this reviewer edit the code it reviews?" is always no; the denial reason goes back to the agent,
which reports the fix as text instead. The stop gate runs your whole check, which can take minutes, so you
opt in once you know its cost.

`guard_destructive` and `guard_agents` add checks on top of Claude Code's own permissions. Neither is a
sandbox: a command can always be written in a form no pattern list recognises (a Python one-liner that calls
`shutil.rmtree`, a path held in a variable set by `$(mktemp -d)`), so keep the permissions below too.

On Windows, Claude Code uses the PowerShell tool when Git Bash is absent, which is why the shell hooks match
`Bash|PowerShell`. The hook commands call `python3`; check once with `/standards:doctor` that it resolves to
a real Python there and not to the Microsoft Store alias, or every hook is skipped. This has not yet been
tested on a Windows machine.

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

The hooks catch destructive commands, but permissions decide what runs without a prompt at all.
[templates/claude/settings.json](../templates/claude/settings.json) is a starting point for
`.claude/settings.json` in a service repository, and `/standards:setup` offers to merge it. Its
[README](../templates/claude/README.md) explains each rule. In short:

- **Deny:** reading real `.env` files (`.env.example` stays readable), private keys and the credential stores
  of ssh, cloud CLIs, Docker, git, PyPI and NuGet; `sudo`; `chmod 777`; a bare `sh`, `bash` or `zsh` (how
  `curl … | sh` runs) and `Invoke-Expression`; `git push --force` or `-f`. Agents read `.env.example` and ask
  for values. Add a `Read` deny for any folder holding customer data.
- **Ask:** every `git push`, merge, rebase, reset, clean, tag, branch delete and remote change; `rm -rf` (a
  deny would also stop `rm -rf dist`, and no allow rule can undo a deny); `gh` commands that write (PR
  create, merge, comment, review; issue edits; `gh api` with `-X`, `--method`, `-f`, `-F` or `--input`);
  `docker compose up` / `down`, `docker rm`; package installs and publishes (`pip install`, `uv add`,
  `dotnet add package`, `dotnet nuget push`).
- **Allow:** builds, tests, linters, type checkers and the repository's `check` command. Read-only commands
  need no rule.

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
