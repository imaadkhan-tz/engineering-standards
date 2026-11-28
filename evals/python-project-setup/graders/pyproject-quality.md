---
type: llm
weight: 1.5
focus: { source: file, path: pyproject.toml }
---

You are shown the final contents of `pyproject.toml` for a new FastAPI service on Python 3.13, managed with
uv. Score these criteria from the file.

1. **One source of truth for dependencies.** A PEP 621 `[project]` table holds the runtime dependencies
   (at least FastAPI and an ASGI server such as uvicorn), with `requires-python` set (for example
   `">=3.13"`).
2. **Dev tools in dependency groups.** Linters, the type checker and test tools are declared in
   `[dependency-groups]` (PEP 735), not in `[project.optional-dependencies]`.
3. **src layout.** The build or tool configuration points at a `src/` layout (for example a
   `[tool.hatch.build]`/`[tool.uv]` setting, `packages = [...]` under `src`, or tool paths such as
   `src = ["src"]`), or nothing contradicts one.
4. **Strict checks configured.** Ruff with an explicit rule selection beyond the defaults; a type checker in
   strict mode (`[tool.pyright]` with `typeCheckingMode = "strict"` or `[tool.mypy]` with `strict = true`);
   and pytest configuration with strict markers/config (or `strict = true`) and warnings treated as errors
   (`filterwarnings = ["error"]`). Configuration for one of these may live in its own file
   (`ruff.toml`, `pyrightconfig.json`); if so it is not visible here, so treat a missing section as
   unknown rather than failing, but at least one of the three must be configured here.

Score PASS only if criteria 1 and 2 hold and at least one of criteria 3 and 4 holds. Otherwise FAIL, naming
the criteria that failed.
