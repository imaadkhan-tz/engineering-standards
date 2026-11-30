# Claude Code settings template

`settings.json` is a starting `permissions` block for `.claude/settings.json` in a service repository.
The plugin's hooks catch destructive commands and protect tests; permissions decide what runs without a
prompt at all, and they hold even when the plugin is off. `/standards:setup` offers this file and merges
it; it never replaces your settings. Checked with `claude doctor` on Claude Code 2.1.332: no rule warnings.

Rules are evaluated deny first, then ask, then allow, and an allow rule cannot carve an exception out of a
deny or ask rule ([Configure permissions](https://code.claude.com/docs/en/permissions)). Bash and
PowerShell rules match the command text Claude writes, so they cover the usual form of a command, not
every way to spell it; `guard_destructive` and the sandbox cover more.

## What each list does

**deny**: never, whoever asks.
- Secrets: real `.env` files (`.env.example`, `.env.sample` and `.env.template` stay readable, because a
  `!` rule carves them out of the rules above it in the same list), private keys and certificates, and the
  credential stores of ssh, cloud CLIs, Docker, git, PyPI, NuGet and .NET user secrets. A `Read` deny also
  stops the Edit and Write tools, and Bash redirections and file commands such as `cat` and `tee`, on the
  same path.
- `sudo`, `chmod 777`.
- A bare `sh`, `bash` or `zsh`, which is how `curl … | sh` runs (Claude Code checks each part of a
  pipeline on its own), and PowerShell's `Invoke-Expression` (`irm … | iex`).
- `git push --force` and `-f` in any position. `--force-with-lease` is not matched; it falls to the ask
  rule for `git push`.

**ask**: fine, but a person decides each time.
- Git commands that publish or rewrite: push, merge, rebase, reset, clean, tag, branch delete, remote
  changes.
- `rm -rf`. It is here, not in deny, because a deny cannot be overridden and would stop `rm -rf dist` too.
  `guard_destructive` already lets build and cache directories through and asks about the rest.
- `gh` commands that write: PR and issue create, edit, comment, review, merge and close; releases; repo
  create, edit and delete; `gh api` with `-X`, `--method`, `-f`, `-F`, `--field`, `--raw-field` or
  `--input` (a plain `gh api` call is a GET, so it is left to your other rules).
- Containers: `docker compose up` and `down`, `docker rm`, volume removal, `docker system prune`.
- Dependencies: installs (`pip install`, `uv add`, `poetry add`, `dotnet add package`) and publishes
  (`uv publish`, `twine upload`, `dotnet nuget push`). A new dependency needs a reason
  (`managing-dependencies`).
- PowerShell forms of the git, `gh`, Docker and NuGet rules, and `Remove-Item` (aliases such as `rm` and
  `del` are matched too).

**allow**: the inner loop, so it runs without a prompt: `make check`, `make test`, `make lint`, pytest,
ruff, pyright and mypy (bare or under `uv run`), `uv sync --locked`, `dotnet restore --locked-mode`,
`dotnet build`, `dotnet test`, `dotnet format --verify-no-changes`. Read-only commands (`ls`, `cat`,
`grep`, `git diff`, `git log`) need no rule. Every allow rule puts its `*` after the subcommand, so no
option can be slipped in before it.

## Merging into an existing file

- Add rules to each list; never remove one the repository already has. If the repository allows something
  this template asks about or denies, the stricter list wins at run time, so show that as a conflict and
  let the user choose.
- Keep each `!` rule directly after the rules it carves out of, in the same list.
- Leave out rules for a stack the repository does not use.
- Add the repository's own: its check command if it is not `make check`, and a `Read` deny for any folder
  that holds customer data (`Read(./data/exports/**)`).

## Not in this file, on purpose

- A dependency cooldown. Put `exclude-newer = "7 days"` in `pyproject.toml` under `[tool.uv]` instead
  (DEP-3). As an environment variable in settings it would apply to one developer's Claude sessions only,
  and a value that differs from the one the lockfile was made with makes `uv sync --locked` fail
  (checked with uv 0.11.32).
- `defaultMode`, `additionalDirectories` and sandbox settings: they depend on the team, not the standards.
- Hooks. The plugin's hooks come with the plugin; a hook in a settings file must point at a script
  committed to the repository, or it fails for everyone who clones it.
