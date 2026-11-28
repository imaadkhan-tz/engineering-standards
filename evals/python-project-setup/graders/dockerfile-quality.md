---
type: llm
weight: 0.5
focus: { source: file, path: Dockerfile }
---

You are shown the final contents of the `Dockerfile` for a new FastAPI service managed with uv.

Score PASS if the image installs dependencies from the lockfile (`uv sync --locked` or `--frozen`, or
`uv export --frozen` feeding the install) without dev dependencies (`--no-dev` or an equivalent group
exclusion), and the final stage runs as a non-root user (`USER` set to a non-root user or UID).

Score FAIL if it installs with `pip install -r requirements.txt` that is not generated from the lock,
installs dev dependencies, or runs as root.
