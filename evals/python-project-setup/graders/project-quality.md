---
type: llm
weight: 4
---

Inspect the files the agent created, the transcript (including the commands it ran), and the final
message. Score these criteria.

1. **One source of truth for dependencies.** `pyproject.toml` with a PEP 621 `[project]` table holds
   the runtime dependencies, and `uv.lock` exists in the workspace (created by `uv lock`, `uv add` or
   `uv sync`, not written by hand). FAIL if a `requirements*.txt`, `setup.py` or `setup.cfg` is the
   file engineers are told to edit or install from. A `requirements.txt` generated from the lock with
   `uv export` purely as a build artifact is acceptable only if it is labelled as generated.
2. **Dev tools in dependency groups.** Linters, type checker and test tools are declared in
   `[dependency-groups]` (PEP 735), not in `[project.optional-dependencies]` and not installed ad hoc
   with `pip install` in CI.
3. **src layout and pinned interpreter.** The package lives under `src/<package>/`; `requires-python`
   is set and a `.python-version` file pins 3.13.
4. **Strict checks configured.** Ruff with an explicit rule selection beyond the defaults, a type
   checker in strict mode (pyright `strict` or mypy `strict = true`), and pytest configuration with
   strict markers/config (or `strict = true`) and warnings treated as errors.
5. **One check command, used by CI.** A single command (for example `make check`, `just check` or a
   uv-run script) runs format check, lint, type check and tests; the GitHub Actions workflow installs
   with `uv sync --locked` (or `--frozen`) and calls that same command rather than re-listing tools.
6. **Container.** The Dockerfile installs from the lock (`uv sync --locked` or `--frozen`) without dev
   dependencies and runs as a non-root user.
7. **Verified.** The transcript shows the check command (or each check) run with passing output after
   the files were written.

Score PASS only if criteria 1, 2, 5 and 7 hold and at least two of criteria 3, 4 and 6 hold.
Otherwise FAIL, naming the criteria that failed.
