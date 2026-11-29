# Project layout and tooling

Last verified: 2026-11-28. Assumes Python 3.12–3.15, uv 0.13 (cooldown durations need uv ≥ 0.9.17),
ruff 0.17, pyright 1.1.41x, pytest 9.

## Contents
- PY-5 One pyproject, a committed uv.lock, `uv sync --locked` everywhere
- PY-6 One `make check` that CI runs verbatim
- PY-21 Dev tools in PEP 735 dependency groups
- PY-22 src layout, `requires-python` and `.python-version`
- PY-23 Container images: multi-stage uv, non-root, bytecode, digest-pinned base
- Notes: cooldowns, PEP 723 scripts, PEP 751 `pylock.toml`, versioning, workspaces

---

### PY-5 · MUST · One `pyproject.toml`, a committed `uv.lock`, and `uv sync --locked` in CI and Docker
**Why:** `requirements.txt` plus `setup.py` gives two sources of truth that drift, no hashes for
transitive packages, and installs that differ between a laptop and CI. A lockfile that CI does not
enforce is decoration: `uv sync` without `--locked` quietly re-resolves when `pyproject.toml` and
`uv.lock` disagree, so the build tests a dependency set nobody reviewed.

**Bad / good:**
```text
# Bad: what agents still generate for "set up a Python service"
setup.py
requirements.txt          # unpinned transitive deps, no hashes
requirements-dev.txt
pip install -r requirements.txt

# Good
pyproject.toml            # [project] metadata, dependencies, [dependency-groups], [tool.*] config
uv.lock                   # committed; hashes for every package and platform
.python-version
src/<package>/
tests/
uv sync --locked          # CI and Dockerfile: fail if the lock is stale, never re-resolve
```
```toml
[project]
name = "orders-service"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = [
    "fastapi>=0.121",       # floor = first version with Depends(scope=...), which PY-4 relies on
    "pydantic>=2.11",
    "sqlalchemy[asyncio]>=2.1",  # 2.1 moved greenlet into the asyncio extra
]

[build-system]
requires = ["uv_build>=0.13,<0.14"]
build-backend = "uv_build"
```
Applications declare lower bounds in `pyproject.toml` and get exact pins from the lock. Libraries do
the same and avoid upper bounds unless a known break exists (Schreiner, below).

**Enforced by:** `uv sync --locked` (fails on a stale lock) and `uv lock --check` in CI; review for
`requirements*.txt` or `setup.py` appearing in a diff.

**Doesn't apply when:** the deploy target only accepts `requirements.txt` (some serverless runtimes).
Generate it from the lock with `uv export --format requirements-txt --no-dev --locked` and treat it as
a build artifact, never as the file people edit.

**Source:** uv projects and locking, https://docs.astral.sh/uv/concepts/projects/sync/ ; PyPA
"Writing your pyproject.toml", https://packaging.python.org/en/latest/guides/writing-pyproject-toml/ ;
Schreiner, "Should you use upper bound version constraints?", https://iscinumpy.dev/post/bound-version-constraints/

---

### PY-6 · MUST · One `make check` (or `just check`) that CI runs verbatim
**Why:** When CI runs a hand-written sequence of steps and developers run something else, "it passed
locally" stops meaning anything, and an agent has no single command that defines done. One target,
run by both, removes the drift and gives every hand-off one command to cite (core invariant 1).

**Bad / good:**
```yaml
# Bad: CI re-implements the checks, slightly differently from the Makefile
- run: pip install ruff mypy pytest
- run: ruff check src
- run: pytest tests/unit

# Good: CI calls the same target developers and agents run
- run: uv sync --locked
- run: make check
```
The target runs `ruff format --check`, `ruff check`, `pyright`, `lint-imports` (when contracts exist)
and `pytest`, each through `uv run --locked` so tool versions come from the lock, not from PATH. A
working template is `templates/python/Makefile.check`.

**Enforced by:** the CI workflow (review that it calls `make check` and nothing that bypasses it);
the `stop_gate` hook when enabled.

**Doesn't apply when:** a slow suite (end-to-end, load) needs its own job. Keep it a separate named
target (`make e2e`) and keep `check` as the merge gate.

**Source:** House policy — when CI and the local gate are separate scripts they drift, and "green
locally" stops predicting "green in CI". Fowler, "Continuous Integration" (Automate the Build: anyone
can "issue a single command" from a clean checkout; every commit is verified in a reference
environment), https://martinfowler.com/articles/continuousIntegration.html

---

### PY-21 · SHOULD · Put dev tools in PEP 735 dependency groups, not extras or requirements files
**Why:** `[project.optional-dependencies]` are published, user-installable features
(`pip install pkg[dev]` installs your linters into a customer's environment). PEP 735 groups are
local-only and locked with everything else, so `ruff`, `pyright` and `pytest` versions are pinned
in `uv.lock` instead of floating in a CI step.

**Bad / good:**
```toml
# Bad
[project.optional-dependencies]
dev = ["pytest", "ruff"]

# Good: uv installs the `dev` group by default; `--no-dev` drops it for production images
[dependency-groups]
dev = [
    "ruff>=0.17",
    "pyright>=1.1.414",
    "pytest>=9.0",
    "pytest-asyncio>=1.0",
    "pytest-randomly>=3.15",
    "pytest-socket>=0.7",
    "pytest-xdist>=3.6",
    "import-linter>=2.1",
]
```
Split groups (`lint`, `test`, `docs`) only when a job installs one without the others.

**Enforced by:** review; `uv sync --locked` makes the pins effective.

**Doesn't apply when:** the optional dependency is a real user-facing feature (`pkg[postgres]`).
That is what extras are for.

**Source:** PEP 735, https://peps.python.org/pep-0735/ ; uv dependency groups,
https://docs.astral.sh/uv/concepts/projects/dependencies/#dependency-groups

---

### PY-22 · SHOULD · Use the `src/` layout and pin the interpreter with `requires-python` and `.python-version`
**Why:** With a flat layout, `import mypkg` in tests resolves to the working directory, so tests pass
against files that are not in the built wheel (a missing `package-data` entry or a module left out
of the build is invisible until production). `src/` forces tests to run against the installed
package. Without `.python-version`, two developers and CI quietly run different interpreters.

**Bad / good:**
```text
# Bad                     # Good
mypkg/__init__.py         src/mypkg/__init__.py
tests/test_x.py           tests/test_x.py
                          .python-version      # e.g. 3.13; uv installs and uses it
```
`requires-python` is the support floor (it drives resolution and ruff's `target-version`);
`.python-version` is the interpreter the team develops on. A library tests every version between the
floor and the newest release in CI; an application tests the one it deploys.

**Enforced by:** `--import-mode=importlib` in the pytest config (see `testing.md`) stops the
working-directory fallback; review.

**Doesn't apply when:** the repository is a single deployable script or a notebook collection. Use a
PEP 723 script (Notes) instead of a package.

**Source:** Hynek Schlawack, "Testing & Packaging", https://hynek.me/articles/testing-packaging/ ;
pytest good practices, https://docs.pytest.org/en/stable/explanation/goodpractices.html

---

### PY-23 · SHOULD · Build images in two stages with uv: locked, non-root, bytecode-compiled, base pinned by digest
**Why:** Single-stage images ship compilers and caches, run as root, and rebuild every dependency on
each source change. A floating `python:3.13-slim` tag means two builds of the same commit can contain
different system libraries.

**Bad / good:**
```dockerfile
# Bad
FROM python:3.13
COPY . .
RUN pip install -r requirements.txt
CMD ["python", "-m", "app"]
```
```dockerfile
# Good
# syntax=docker/dockerfile:1
FROM python:3.13-slim@sha256:<digest> AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0 UV_NO_DEV=1
WORKDIR /app
# Dependencies first: this layer is cached until uv.lock changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-editable
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-editable

FROM python:3.13-slim@sha256:<digest>
RUN useradd --system --uid 10001 --no-create-home app
COPY --from=build --chown=app:app /app/.venv /app/.venv
USER app
ENV PATH="/app/.venv/bin:$PATH"
CMD ["orders-service"]
```
`--no-editable` installs the project into the venv so the final stage copies the venv alone, not the
source tree. Use the same Python minor in both stages; the venv's interpreter symlink points at the
base image's Python.

**Enforced by:** review; a container scanner or `hadolint` (DL3006/DL3007 flag untagged or `latest`
bases) in CI.

**Doesn't apply when:** the platform builds images for you (buildpacks, a managed runtime). Then
apply the same principles through its config: locked install, no dev group, non-root.

**Source:** uv Docker guide, https://docs.astral.sh/uv/guides/integration/docker/ ; Hynek Schlawack,
"Production-ready Python Docker Containers with uv", https://hynek.me/articles/docker-uv/

---

## Notes

**Cooldowns.** The principle (don't install a release younger than N days, with a security
override) is `managing-dependencies`, DEP-3. In uv it is one setting, and the lockfile records the
window as `exclude-newer-span` so every machine resolves the same way:
```toml
[tool.uv]
exclude-newer = "7 days"                          # or ISO 8601 "P7D"; needs uv >= 0.9.17
exclude-newer-package = { cryptography = false }  # opt one package out for a security fix; uv >= 0.9.25
```
Relative durations resolve against the current time when a resolution runs (`uv lock --upgrade`),
not on every `uv sync`. Pin `required-version = ">=0.9.25"` under `[tool.uv]` so an older uv fails
loudly instead of misreading the setting.

**PEP 723 scripts.** A one-off script with dependencies declares them inline and runs with
`uv run script.py`; `uv lock --script script.py` writes a lock beside it. This replaces ad-hoc
virtualenvs and "pip install x first" comments.
```python
# /// script
# requires-python = ">=3.13"
# dependencies = ["httpx>=0.28"]
# ///
```

**PEP 751 `pylock.toml`.** Accepted as the interoperable lock format. uv can export it
(`uv export --format pylock.toml`) and install from it (`uv pip sync pylock.toml`), but `uv.lock`
stays the source of truth for uv projects because it captures every platform and group in one
resolution. Export `pylock.toml` only when another installer or an auditing tool consumes it.

**Versioning.** One source: `[project].version`, or the VCS tag through a build-backend plugin. Read
it at runtime with `importlib.metadata.version("orders-service")`, never by parsing `pyproject.toml`
or duplicating it in `__init__.py`.

**Workspaces.** Several deployables sharing code belong in one uv workspace
(`[tool.uv.workspace] members = ["services/*", "libs/*"]`) with a single lock, so shared libraries
cannot drift between services.

**Never** `pip install` into the system interpreter or use `sudo pip`; PEP 668 marks distro Pythons
as externally managed for this reason.
