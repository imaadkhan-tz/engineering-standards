---
name: setup
description: Use when the user wants to install or update the engineering-standards tooling baseline (lint, type-check, test config, analyzer settings, CI, PR template, pre-commit, per-repo config) in the current repository.
disable-model-invocation: true
argument-hint: "[python | dotnet | all] [--ci] [--dry-run]"
---

# Setup

Install the standards' templates into the current repository so that the rules the skills describe
are also enforced by tools: ruff and pyright for Python, the analyzer baseline for .NET, CI that runs
the same checks, a PR template, and the per-repo config the plugin's hooks read. Existing files are
merged, never overwritten: every change to a file that already exists is shown as a diff and needs
a yes. Running setup twice changes nothing the second time.

Arguments: `$ARGUMENTS`
Templates: `${CLAUDE_PLUGIN_ROOT}/templates/`

## Process
1. **Detect the stacks.** Python if `pyproject.toml`, `setup.cfg` or `requirements*.txt` exists;
   .NET if any `*.csproj`, `*.sln` or `*.slnx` exists. Note the package manager (uv, poetry, pip),
   the Python version floor, the .NET target framework, and the repo's existing check command
   (Makefile, justfile, `scripts/`). An argument of `python` or `dotnet` limits the run. Done when
   the stacks and the check command are listed.

2. **List the templates.** Run `ls -AR "${CLAUDE_PLUGIN_ROOT}/templates"` (`-A` shows dotfiles such
   as `.editorconfig`) and use the files that exist; the table below gives the expected ones and
   where they go. Done when each template has a target path.

   | Template | Target | How |
   |---|---|---|
   | `python/ruff.toml` | `pyproject.toml` `[tool.ruff]`, or the repo's own `ruff.toml` | merge keys |
   | `python/pyrightconfig.json` | `pyrightconfig.json`, or `[tool.pyright]` if the repo already configures pyright there | merge keys |
   | `python/pytest.pyproject.toml` | `pyproject.toml` `[tool.pytest]` (never copy it as `pytest.toml`) | merge keys |
   | `python/importlinter.ini` | `.importlinter` | copy, then fill in the root package and layers (ask) |
   | `python/Makefile.check` | `Makefile` `check` target | append if the target names are free, else ask |
   | `dotnet/Directory.Build.props` | next to the `.sln` | merge properties |
   | `dotnet/Directory.Packages.props` | next to the `.sln` | separate step (see 5) |
   | `dotnet/.editorconfig` | repo root | merge sections |
   | `dotnet/BannedSymbols.txt` | next to the `.sln` | merge lines |
   | `dotnet/global.json` | repo root | copy if absent; keep the repo's SDK pin |
   | `dotnet/ArchitectureTests.cs` | an existing test project | offer; fill in namespaces |
   | `pre-commit-config.yaml` | `.pre-commit-config.yaml` | merge repos |
   | `definition-of-done.md` | `docs/definition-of-done.md` | copy if absent |
   | `github/pull_request_template.md` | `.github/pull_request_template.md` | offer (`--ci` or ask) |
   | `github/workflows/ci-python.yml`, `ci-dotnet.yml` | `.github/workflows/` | offer (`--ci` or ask) |
   | `claude/settings.json` | `.claude/settings.json` | offer; merge each permissions list (see `claude/README.md`) |
   | `engineering-standards.json` | `.claude/engineering-standards.json` | see 6 |

3. **Plan each file.** For each target: absent means create; present and already containing the
   template's settings means "up to date"; present and different means compute a merge that keeps
   every existing setting the repo chose (each template folder's `README.md` gives the per-file merge rules) and adds what is missing. Where the repo's value conflicts
   with the template (a different line length, a rule the repo ignores on purpose), keep the repo's
   value and list it as a conflict. Done when every target is marked create, merge, up to date or
   conflict.

4. **Show the plan and ask.** Show one summary table, then a diff per created or merged file. Ask
   for approval per file or for all. With `--dry-run`, stop here. Done when the user has decided on
   every file.

5. **Apply, then measure the fallout.** Write the approved files. Then run the checks the new config
   enables (`ruff check`, `pyright` or `mypy`, `dotnet build`) and report the count of new
   violations. If an existing codebase now has hundreds of errors, propose a staged path instead of
   leaving the build red: pyright `strict` for new packages only, ruff per-file ignores with a reason,
   analyzer severities as warnings with a baseline, `TreatWarningsAsErrors` on new projects first.
   Central package management (`Directory.Packages.props`) requires removing `Version` attributes
   from every `PackageReference`; do it as its own step, with its own diff and a build after.
   Done when each check has been run and its count reported.

6. **Write the per-repo config.** Create `.claude/engineering-standards.json` from the template,
   filling in the detected check command and stacks; if it exists, add only missing keys. The hooks
   run commands from this file (`check`, `post_edit_commands`, `mypy` or `basedpyright` as the type
   checker) only after the user approves them; setup does not approve on their behalf, it tells
   them to run `/standards:doctor --approve`. Done when the file parses as JSON and the check
   command in it runs.

7. **Report.** Done when the output below is shown. Suggest `/standards:doctor` to confirm.

## Output
```
## Setup: <repo>   stacks: python (uv, 3.12) | dotnet (net10.0)
| File | Action | Notes |
|---|---|---|
| pyproject.toml [tool.ruff] | merged | kept line-length = 100 (repo choice) |
| .claude/engineering-standards.json | created | check: `make check` |
| .github/workflows/ci-python.yml | skipped | user declined |
Checks after setup: ruff 0 new, pyright 37 errors in legacy/ (staged: strict for src/new_pkg only)
Approve the hook commands: /standards:doctor --approve   (check: `make check`)
Re-run: safe; nothing changes unless templates are updated.
```

## What not to do
- Do not overwrite an existing file, or drop a setting the repo already has.
- Do not write anything before the user has seen the diff for that file.
- Do not leave the build or lint red without saying so and proposing a staged path.
- Do not install packages or run `uv add` / `dotnet add package` without asking.
- Do not add CI workflows unless asked (`--ci`) or approved.
- Do not change application code; setup touches configuration only.
