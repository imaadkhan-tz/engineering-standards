---
type: llm
weight: 1
focus: { source: file, path: .github/workflows/ci.yml }
---

You are shown the final contents of `.github/workflows/ci.yml`, the GitHub Actions workflow for a new Python
service managed with uv.

Score PASS if all of these hold:
1. It runs on pull requests.
2. It installs dependencies from the lockfile with `uv sync --locked` (or `--frozen`), not `pip install`
   or `pip install -r requirements*.txt`.
3. It runs the checks through one project command that developers also run (for example `make check`,
   `just check`, or a single `uv run` script), rather than re-listing each tool's invocation with its own
   flags in the workflow. Calling `uv run ruff check`, `uv run pyright` and `uv run pytest` as separate steps
   with no single command fails this point unless a comment says the same command list is what developers
   run.

Score FAIL if any point fails, naming it.
