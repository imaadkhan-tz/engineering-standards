# Testing: Python specifics

Last verified: 2026-11-29. Assumes pytest 9.2, pytest-asyncio 1.5, pytest-randomly 5.1, pytest-xdist
3.8, pytest-socket 0.8, Hypothesis 6.170, testcontainers 4.15, time-machine 3.6, diff-cover 11,
mutmut 3.9, SQLAlchemy 2.1.

The principles (test behaviour through public interfaces, mock only what you don't own, independent
expected values, real database, determinism, coverage as a floor, never weaken a test) are in
`writing-tests`, TST-1 to TST-8. This file is the Python machinery.

## Contents
- PY-15 Strict pytest configuration: strict mode, warnings as errors, importlib, random order, no network
- PY-29 Hypothesis for parsers, serialisers and invariants, with a shared CI example database
- PY-30 Persistence tests on a real database container with per-test rollback
- Notes: xdist, fakes and autospec, time, diff coverage, mutation testing, small pytest habits

---

### PY-15 · MUST · Run pytest strictly: `strict = true`, warnings as errors, importlib mode, random order, sockets disabled
**Why:** Default pytest is forgiving in ways that hide broken tests. A misspelt marker
(`@pytest.mark.intergration`) is a warning, so the test runs in the wrong job or never. An `xfail`
that starts passing is silently accepted. Deprecation warnings scroll past until the upgrade that
removes the API. Tests that pass only in file order, or only with the network up, pass on a laptop and
fail at random in CI.

**Bad / good:**
<!-- snippet: py-15-pytest-config -->
```toml
# Bad: nothing, or only addopts = "-v"

# Good (pytest >= 9; the full commented version is templates/python/pytest.pyproject.toml)
[tool.pytest]
minversion = "9.0"
strict = true                     # strict_config, strict_markers, strict_xfail, strict_parametrization_ids
addopts = ["-ra", "--import-mode=importlib", "--disable-socket", "--allow-unix-socket",
           "--allow-hosts=127.0.0.1,localhost,::1"]
filterwarnings = ["error"]
asyncio_mode = "strict"
asyncio_default_fixture_loop_scope = "function"
```
With pytest-randomly installed, every run shuffles test order and reseeds `random`, Faker and
NumPy from a printed seed; reproduce with `--randomly-seed=<seed>`. An order-dependent failure is a
shared-state bug in the tests or the code, never a reason to pin the order.

On pytest 8, write the same settings under `[tool.pytest.ini_options]` with `--strict-markers
--strict-config` in a string `addopts` and `xfail_strict = true`.

**Enforced by:** the config itself; `make check` runs it in CI.

**Doesn't apply when:** a third-party library emits a warning you cannot fix. Add one narrow
`filterwarnings` entry (`"ignore:<message regex>:DeprecationWarning:<module>"`) with a comment naming
the upstream issue. Never a blanket `"ignore::DeprecationWarning"`.

**Source:** pytest configuration and `strict`, https://docs.pytest.org/en/stable/reference/customize.html ;
pytest good practices (`importlib` mode), https://docs.pytest.org/en/stable/explanation/goodpractices.html ;
pytest-socket, https://github.com/miketheman/pytest-socket ; pytest-randomly,
https://github.com/pytest-dev/pytest-randomly

---

### PY-29 · SHOULD · Use Hypothesis for parsers, serialisers and invariants, and share the CI example database
**Why:** Example tests check the inputs the author thought of. Parsers, money arithmetic, pagination
cursors and anything with a round-trip (`decode(encode(x)) == x`) fail on the inputs nobody thought
of: empty strings, surrogate pairs, `-0.0`, the maximum page size. A failure Hypothesis finds once in
CI and never again is wasted unless the failing example is saved and replayed.

**Bad / good:**
```python
# Bad: three hand-picked cursors
@pytest.mark.parametrize("offset", [0, 10, 500])
def test_cursor_round_trip(offset: int) -> None: ...

# Good: the property, over the whole input space
@given(st.integers(min_value=0, max_value=2**31 - 1), st.sampled_from(SortKey))
def test_cursor_round_trips(offset: int, sort: SortKey) -> None:
    assert Cursor.decode(Cursor(offset, sort).encode()) == Cursor(offset, sort)
```
<!-- snippet: py-29-hypothesis-profiles -->
```python
# tests/conftest.py: CI writes failures to a directory it uploads as an artifact. Developers opt in
# to replaying CI's failures, read-only: HYPOTHESIS_REPLAY_CI=1 pytest --force-enable-socket
import os

import pytest
from hypothesis import settings
from hypothesis.database import (DirectoryBasedExampleDatabase, GitHubArtifactDatabase,
                                 MultiplexedDatabase, ReadOnlyDatabase)

REPLAY_CI = os.environ.get("HYPOTHESIS_REPLAY_CI") == "1"
local = DirectoryBasedExampleDatabase(".hypothesis/examples")
settings.register_profile("ci", database=local, deadline=None, print_blob=True)
settings.register_profile("dev", database=local)
if REPLAY_CI:
    # path= keeps conftest import free of storage access; the download happens in the first test.
    from_ci = GitHubArtifactDatabase("<owner>", "<repo>", path=".hypothesis/github-artifacts")
    settings.register_profile("dev", database=MultiplexedDatabase(local, ReadOnlyDatabase(from_ci)))
settings.load_profile("ci" if os.environ.get("CI") else "dev")

def pytest_configure(config: pytest.Config) -> None:
    if REPLAY_CI:  # best effort: a missing token or artifact warns instead of failing every test
        config.addinivalue_line("filterwarnings", "default:.*artifact:hypothesis.errors.HypothesisWarning")
```
Two things in PY-15 shape this. `filterwarnings = ["error"]` turns Hypothesis's warnings into
failures: building a `GitHubArtifactDatabase` without `path=` at conftest import raises
`HypothesisSideeffectWarning`, and a failed download (no token, no artifact yet) raises
`HypothesisWarning` in every test. `--disable-socket` blocks the download itself. So replaying is
opt-in, needs sockets, and relaxes only the artifact warnings, only when opted in.
`deadline=None` in CI because shared runners make timing noise look like a failure; keep the
deadline locally to catch real slowness. `print_blob=True` prints a `@reproduce_failure` line.

**Enforced by:** review; `test-auditor` flags parsers and serialisers without a property test.

**Doesn't apply when:** the code is a thin pass-through with no input space worth searching, or the
oracle would reimplement the code under test (TST-3).

**Source:** Hypothesis settings and profiles, https://hypothesis.readthedocs.io/en/latest/reference/api.html#settings ;
example databases, https://hypothesis.readthedocs.io/en/latest/reference/api.html#database

---

### PY-30 · SHOULD · Run persistence tests against a real database container, one per session, with per-test rollback
**Why:** SQLite standing in for Postgres has different types, constraint enforcement, locking and SQL;
an ORM mock tests nothing at all. A container per test is too slow, so teams give up and mock. One
container per session with each test inside a rolled-back transaction is both real and fast.

**Bad / good:**
```python
# Bad
engine = create_engine("sqlite://")       # not the database you run

# Good: tests/conftest.py
from testcontainers.community.postgres import PostgresContainer   # older 4.x: testcontainers.postgres

@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    with PostgresContainer("postgres:17-alpine", driver="psycopg") as pg:
        eng = create_engine(pg.get_connection_url())
        run_migrations(eng)                # the real Alembic migrations, not metadata.create_all()
        yield eng
        eng.dispose()

@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with engine.connect() as conn:
        outer = conn.begin()
        # Code under test may call commit(); it releases a SAVEPOINT, the outer transaction stays open.
        with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
            yield s
        outer.rollback()
```
Pin the image to the major version you run in production. Mark these tests `integration` so the
inner loop can skip them (`-m "not integration"`) while `make check` runs them.

**Enforced by:** review; `data-reviewer` flags `sqlite://` in tests of Postgres-backed code.

**Doesn't apply when:** the test is about the code that manages transactions itself (commit
boundaries, isolation, retries on serialization failure). Give those a fresh database or truncate
between tests, because the rollback fixture hides exactly what they test.

**Source:** SQLAlchemy, "Joining a Session into an External Transaction",
https://docs.sqlalchemy.org/en/21/orm/session_transaction.html#joining-a-session-into-an-external-transaction-such-as-for-test-suites ;
testcontainers-python, https://testcontainers-python.readthedocs.io/

---

## Notes

**xdist.** `pytest -n auto` in CI. A session fixture runs once per worker, so each worker starts its
own container unless you share one container and create a database per worker from the `worker_id`
fixture. With xdist, pytest-randomly shuffles within each worker using the same seed.

**Fakes and autospec.** Fake your own `Protocol` ports with small in-memory classes; the domain test
then reads like the domain. When you must patch, use `mock.create_autospec(Thing, instance=True)` or
`patch(..., autospec=True)` so a renamed method or wrong signature fails the test instead of passing
against a `Mock` that accepts anything.

**Time.** Inject a clock (`Callable[[], datetime]`) into code you own. Use time-machine
(`time_machine.travel(datetime(2026, 3, 29, 1, 30, tzinfo=UTC), tick=False)`, or its `time_machine`
fixture) only for code you cannot inject into. It patches at the C level, so it also covers
`datetime.now` inside libraries. Never `time.sleep` in a test.

**Async tests.** Mark them `@pytest.mark.asyncio`; strict mode fails an unmarked async test instead
of reporting a pass for a coroutine that never ran. pytest-asyncio 1.0 removed the `event_loop`
fixture; set the loop scope with `@pytest.mark.asyncio(loop_scope="session")` or on the fixture.
Asyncio patterns themselves are in `writing-concurrent-code` (`references/python-asyncio.md`).

**Coverage on the diff.** `pytest --cov=src --cov-branch --cov-report=xml` then
`diff-cover coverage.xml --compare-branch=origin/main --fail-under=90`. This gates the lines the PR
changed, which is the number that means something (TST-7). Don't gate on the global percentage.

**Mutation testing.** On critical modules (pricing, authorization, money movement), run mutmut
periodically or on PRs that touch them: `[tool.mutmut] source_paths = ["src/orders/pricing/"]` then
`mutmut run`. mutmut 3.9 renamed `paths_to_mutate` to `source_paths` and warns on the old key, which
`filterwarnings = error` does not see (it runs outside pytest). Surviving mutants are missing assertions.

**Small habits that catch real bugs.**
- `pytest.raises(SomeError, match="...")`, never a bare `pytest.raises(Exception)` (ruff `PT011`),
  and only the one raising statement inside the block (`PT012`).
- `@pytest.mark.parametrize(..., ids=[...])` or `pytest.param(..., id="...")` so a failure names the
  case; `strict_parametrization_ids` rejects duplicates.
- `@pytest.mark.usefixtures("db")` instead of an unused fixture argument (ruff `ARG001`).
- Warnings raised from a third-party import (a `DeprecationWarning` at import time) fail collection
  under `filterwarnings = error`. Recent testcontainers releases moved modules under
  `testcontainers.community`, and the old import path warns; import from the new path rather than
  ignoring the warning.
