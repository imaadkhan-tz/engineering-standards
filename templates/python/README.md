# Python templates

`/standards:setup` installs these into a Python project. It merges and never overwrites: an existing
setting in the project wins, and every change is shown as a diff before it is written. The rationale
for each choice is in the `python-standards` skill (`references/project-and-tooling.md`,
`typing.md`, `style-and-idioms.md`, `testing.md`). All five files were run together on a fresh
`uv init --package` project with ruff 0.17.6, pyright 1.1.414, pytest 9.2.0 and import-linter 2.17
on 2026-11-28, and `make check` passed.

**`ruff.toml`**: the curated lint baseline. If the project keeps tool config in `pyproject.toml`
(the default), setup rewrites each table under `[tool.ruff]` and adds only the `select` families,
`ignore` entries, per-file ignores and banned APIs the project lacks; it never removes a rule the
project already selects or un-ignores one it ignores. If the project has its own `ruff.toml` or
`.ruff.toml`, setup merges into that file instead. Setup sets `target-version` from the floor of
`requires-python` rather than copying `py312`. It then runs `ruff check --statistics` and reports
the count per rule, so the team can decide between fixing now and a dated per-file ignore; it does
not auto-fix.

**`pyrightconfig.json`**: strict mode plus four rules strict leaves off
(`reportUnnecessaryTypeIgnoreComment`, `reportImplicitOverride`, `reportPropertyTypeMismatch`,
`reportImportCycles`), with private-usage checks relaxed under `tests/`. `reportUnreachable` is
deliberately left off: it flags the `case _: assert_never(x)` arm of every exhaustive `match`. It also sets `enableTypeIgnoreComments: false`: pyright treats `# type: ignore[code]` as a
blanket suppression whatever the code says, so only rule-scoped `# pyright: ignore[rule]` comments
work. Setup leaves this setting out when the project also runs mypy. If the project already configures pyright in `[tool.pyright]`, setup merges there instead:
`pyrightconfig.json` takes precedence over `[tool.pyright]` when both exist, so creating it next to
an existing config would silently replace that config. `pythonVersion` is set from
`requires-python`. If the project gates on mypy instead, setup leaves pyright out and checks that
mypy runs with `strict = true`, `warn_unreachable = true` and `enable_error_code =
["ignore-without-code"]`, then reports what is missing. On a legacy codebase that fails strict,
setup proposes the `strict = ["src/<new_package>"]` path list so new code is strict from day one.

**`pytest.pyproject.toml`**: a snippet for `pyproject.toml`, never a file to copy. Pytest 9 treats a
`pytest.toml` in the project root as the config file and gives it precedence over `pyproject.toml`
even when empty, so copying it would silently drop the project's config. Setup merges the
`[tool.pytest]` table key by key: list values (`addopts`, `filterwarnings`, `markers`) are unioned,
scalar values the project already sets are kept. If the project pins pytest below 9, setup writes
the `[tool.pytest.ini_options]` form described in the file header. It adds the plugins the snippet
relies on (pytest-asyncio, pytest-randomly, pytest-socket, pytest-xdist) to the `dev` dependency
group, and reports any test that fails under `--disable-socket` or random order rather than
weakening the config.

**`importlinter.ini`**: an example layers, forbidden and independence contract with placeholder
package names. Setup copies it to `.importlinter` only after replacing `your_service` with the real
top-level package and asking which layers exist; with no answer, it skips the file and drops the
`imports` target from the Makefile. A contract that names modules the project does not have is
worse than none.

**`Makefile.check`**: the `check` target CI runs verbatim (format check, lint, type check, import
contracts, tests). Setup appends the targets to an existing `Makefile` only if the target names are
free; if `check` already exists, it shows the difference and asks. For a project that uses `just`,
it writes the same commands as a `check` recipe. Setup then points the CI workflow at `make check`
so that local and CI definitions of done cannot drift.
