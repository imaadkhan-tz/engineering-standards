---
name: python-standards
description: Use when writing, reviewing or refactoring Python code, tests or conftest.py files, editing pyproject.toml, uv.lock or other Python project configuration, or building FastAPI, Pydantic, SQLAlchemy or LLM-calling Python services.
paths:
  - "**/*.py"
  - "**/pyproject.toml"
  - "**/uv.lock"
  - "**/conftest.py"
---

# Python standards

Production Python fails in a small number of ways that tests rarely catch: a blocking call on the
event loop, a commit that happens after the client already has its 201, a Pydantic v1 validator that
imports fine and validates nothing, a naive datetime, a model output parsed with `.get(..., default)`.
A strict toolchain (uv with a lock, ruff, pyright strict, a strict pytest config, one `make check`)
catches some of them mechanically: the v1 validator, the naive datetime, the visible blocking calls.
The late commit and the unparsed model output pass every tool and every happy-path test; only a test
that forces the failure, or a reviewer who knows the pattern, finds them. So let tools carry what they
can and spend human and agent attention on the rest. General
principles live in the topic skills (`handling-errors`, `writing-tests`, `writing-concurrent-code`,
`evolving-schemas`, `securing-boundaries`); this skill is how they look in Python 3.12–3.15.

## When to use
- Writing or reviewing any Python in a backend service, library, script or test suite.
- Creating a Python project, or editing `pyproject.toml`, `uv.lock`, `conftest.py`, a Dockerfile for
  a Python service, or the CI step that runs Python checks.
- FastAPI endpoints and dependencies, Pydantic models, pydantic-settings, SQLAlchemy models,
  sessions and queries, Alembic migrations, and code that calls an LLM.

## When not to use
- Notebooks and throwaway analysis that will never run in production; apply only PY-5 and PY-9.
- Code in another language that merely shells out to Python; use that language's pack.
- Design questions that are not Python-specific (module boundaries, API shape, retry policy): open
  `designing-modules`, `designing-apis` or `building-reliable-services`.

## Process
1. **Read the project's toolchain first.** Open `pyproject.toml`, the Makefile or justfile, and the
   CI workflow. Don't read `uv.lock` (long and generated); get resolved versions with
   `uv tree --depth 1 --frozen` or `uv pip show <package>`. Note the Python floor (`requires-python`),
   the type checker and its mode, the ruff rule set, the pytest config, and the single check command.
   Done when you can name the command that defines "done" for this repo; if there is none, say so and
   propose PY-6 rather than inventing one silently.
2. **Match the repo, then the standard.** Follow the project's existing libraries and patterns (its
   HTTP client, its test doubles, its settings object). Where the repo is silent, use the rules
   below. Done when every new import is either already a dependency or added to `pyproject.toml`
   through `uv add` with a stated reason (no hand-edited lock, no `pip install`).
3. **Write types and boundaries first.** Define the request and response models, the domain values,
   and any `Protocol` port before the logic. Done when untrusted data (HTTP bodies, env, files, queue
   messages, model output) enters only through a Pydantic model with bounds, and everything past it
   is typed without `Any`.
4. **Write the code, then the failure tests.** For each new path, a test for the expected failure
   (invalid input, not found, conflict, dependency down, commit failure) as well as the happy path.
   Done when each new test fails if you revert the change.
5. **Run the gate.** `make check` (or the repo's equivalent): `ruff format --check`, `ruff check`,
   pyright, import contracts, pytest. Exercise the changed path for real once: a request against the
   app, the CLI, or the script. Done when you can paste the command output, with zero new
   suppressions, or each new suppression names its rule and reason.

## Rules
Ordered by impact. Full entries, with examples, exceptions and sources, are in `references/`; the
file is named after each rule. PY-21 to PY-33 appear only in the references.

- PY-1: Use Pydantic v2 APIs only: `field_validator`, `model_validator`, `ConfigDict`, `model_dump`; never `@validator`, `class Config` or `.dict()`. (fastapi-pydantic)
- PY-2: Make input models forbid unknown fields (`extra="forbid"`) and bound every string, collection and number. (fastapi-pydantic)
- PY-3: Never block inside an `async def` endpoint; a sync-only dependency means a `def` endpoint. (fastapi-pydantic)
- PY-4: Commit the unit of work before the response is sent: `Depends(..., scope="function")` or an explicit commit in the use case. (fastapi-pydantic)
- PY-5: Use one `pyproject.toml`, a committed `uv.lock`, and `uv sync --locked` in CI and Docker; never `requirements.txt` or `setup.py` as the source of truth. (project-and-tooling)
- PY-6: Keep one `make check` that CI runs verbatim. (project-and-tooling)
- PY-7: Pass pyright strict on changed code; no implicit `Any`; every suppression names a rule and a reason. (typing)
- PY-8: Do no I/O, environment reads or client construction at import time; build them in the lifespan or app factory. (style-and-idioms)
- PY-9: Use timezone-aware datetimes only; UTC inside, convert at the edges. (style-and-idioms)
- PY-10: Never catch `BaseException` or swallow cancellation; handle task-group failures with `except*`. (errors)
- PY-11: Write 2.0-style SQLAlchemy, one session per unit of work, with the transaction opened at the use-case layer. (sqlalchemy)
- PY-12: In async SQLAlchemy, make relationships `lazy="raise"`, load them explicitly, and set `expire_on_commit=False`. (sqlalchemy)
- PY-13: Declare a response model for every endpoint, separate from the ORM entity. (fastapi-pydantic)
- PY-14: Parse model output into a Pydantic schema before anything uses it; fail explicitly when it does not parse. (ai-services)
- PY-15: Run pytest strictly: `strict = true`, warnings as errors, importlib mode, random order, sockets disabled. (testing)
- PY-16: Never call a real model API from unit tests; give the client a stub mode chosen by settings. (ai-services)
- PY-17: Give every model call an explicit timeout, a retry cap at one layer, and a token budget. (ai-services)
- PY-18: Type dependencies as `Protocol` ports, built at startup and injected through `Depends`. (fastapi-pydantic)
- PY-19: Load settings once at startup with pydantic-settings; type secrets as `SecretStr`. (fastapi-pydantic)
- PY-20: Make domain values frozen, slotted dataclasses (or attrs); keep Pydantic at the boundary. (style-and-idioms)

Reference-only rules: PY-21 dependency groups, PY-22 src layout, PY-23 container images
(project-and-tooling); PY-24 illegal states unrepresentable, PY-25 floor-version syntax (typing);
PY-26 `assert` is not validation, PY-27 composition over inheritance (style-and-idioms); PY-28
`add_note` and `from None` (errors); PY-29 Hypothesis, PY-30 database containers with rollback
(testing); PY-31 durable queues, PY-32 domain exceptions and RFC 9457 (fastapi-pydantic); PY-33
`MappedAsDataclass` (sqlalchemy).

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "`@validator` still works in v2." | It imports, warns where nobody looks, and its `pre`/`always`/`each_item` semantics moved. It is also the clearest sign the code was never reviewed against current docs. |
| "Ignoring extra fields is more forgiving for clients." | It turns a client's typo into a silent default and a reused model into mass assignment. Forgiveness belongs in versioning, not in dropped data. |
| "It's `async def`, so it's non-blocking." | `async def` only moves the code onto the loop. One sync call inside blocks every request on the worker. |
| "The dependency commits after `yield`; that's the FastAPI pattern." | By default that code runs after the response is sent. The client sees 201 for a write that can still fail. |
| "requirements.txt is simpler and everyone knows it." | It has no hashes for transitive packages and drifts from `pyproject.toml`. `uv add` and `uv sync --locked` are fewer steps, not more. |
| "Strict typing slows us down; basic mode is fine." | Basic mode passes unannotated functions and unknown library types, so it checks the code that needed it least. Strict on new packages costs minutes and pays back on the first refactor. |
| "`# type: ignore[arg-type]` is scoped." | Pyright ignores the bracket and suppresses everything on the line. Use `# pyright: ignore[rule]` with a reason. |
| "The SDK has sensible defaults for timeouts and retries." | The official LLM SDKs default to 600 s and 2 retries. In a request path that is a 30-minute worst case. |
| "Calling the real model in tests proves it works." | It proves it worked once, for money, flakily. Test the parsing and logic against a stub; evaluate the model in a separate, budgeted run. |
| "Pydantic everywhere is consistent." | It validates on every internal construction, coerces types, and couples the domain to the wire format. Parse at the edge, then use plain frozen data. |

## Red flags
- `from pydantic import validator`, `root_validator`, `class Config:` inside a model, `.dict()`, `.parse_obj(`, `orm_mode`.
- A request model with no `model_config = ConfigDict(extra="forbid")` (or base class that sets it), or a bare `str`/`list[...]` field with no `Field(max_length=...)`.
- `requests.`, `time.sleep(`, `boto3`, a sync `Session` or `open(` inside `async def`.
- `yield session` followed by `commit()` in a dependency without `scope="function"`.
- `requirements.txt`, `setup.py`, `setup.cfg` or `pip install` added in a diff; `uv sync` without `--locked` in CI or a Dockerfile.
- `# type: ignore` (with or without a code) in a pyright project; `Any`, `dict[str, Any]` or `cast(` in new signatures.
- Module-level `Settings()`, `create_engine(`, `httpx.AsyncClient()`, `OpenAI()`, `Anthropic()` or `os.environ[...]`.
- `datetime.utcnow()`, `datetime.now()` with no tz, `strptime` without `%z`.
- `except BaseException`, bare `except:`, `with suppress(Exception)`, or `except ValueError` wrapped around `async with TaskGroup()`.
- `session.query(`, `session.commit()` inside a repository method, `relationship()` without `lazy=` in async code.
- An endpoint returning `dict[str, Any]`, `Any` or an ORM entity; `HTTPException` raised from a service or repository.
- `json.loads(` on a completion, `.get("field", default)` on model output, `patch("anthropic...")` or `patch("openai...")` in tests.
- A model client constructed without `timeout=` and `max_retries=`, or a `@retry` decorator around an SDK call.
- `@pytest.mark.skip`, `filterwarnings = ["ignore::DeprecationWarning"]`, or `-p no:randomly` added to make the suite pass.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "The checks pass." | `make check` (or the repo's single gate) output from this session. | "ruff is clean" alone; a run from before the last edit. |
| "Types are sound." | pyright strict output on the changed files with 0 errors and no new blanket suppressions. | "It runs." |
| "Input is validated." | A test posting an unknown field and an over-length value, each getting 422. | The model has type hints. |
| "Nothing blocks the loop." | `ruff check --select ASYNC` clean and a run with `PYTHONASYNCIODEBUG=1` showing no slow callbacks on the path. | "Everything is `async def`." |
| "The write is durable when we return 2xx." | A test that forces a commit failure and asserts a non-2xx status. | "It uses a unit-of-work dependency." |
| "The lock is respected." | CI and the Dockerfile run `uv sync --locked`; `uv lock --check` passes. | `uv.lock` exists in the repo. |
| "No N+1." | A query-count assertion on the endpoint. | "I used `selectinload`" without a count. |
| "Model output is handled." | Tests feeding malformed, truncated and out-of-enum outputs, asserting the typed error. | A happy-path test with a canned good answer. |

## References
- [references/project-and-tooling.md](references/project-and-tooling.md): uv, `pyproject.toml`, the lock, dependency groups, src layout, Docker, cooldowns, PEP 723 and PEP 751. Open when creating a project or touching packaging, CI or the Dockerfile.
- [references/typing.md](references/typing.md): pyright strict, the mypy alternative, ty and Pyrefly status, `NewType`, exhaustive `match`, PEP 695, `@override`, 3.14 annotations. Open when adding types or a suppression.
- [references/style-and-idioms.md](references/style-and-idioms.md): the ruff baseline, import-time work, datetimes, dataclasses versus Pydantic, composition, 3.15 additions. Open when writing new modules or reviewing idioms.
- [references/errors.md](references/errors.md): `BaseException`, cancellation, `except*`, `add_note`, `from None`, `suppress`, 3.14 syntax. Open with `handling-errors` whenever you write `except`.
- [references/testing.md](references/testing.md): strict pytest config, pytest-socket, randomly, xdist, Hypothesis profiles, testcontainers with rollback, time-machine, diff-cover, mutmut. Open with `writing-tests` when setting up or writing tests.
- [references/fastapi-pydantic.md](references/fastapi-pydantic.md): Pydantic v2, input bounds, async versus def, unit-of-work scope, response models, ports, settings, queues, problem details, workers and health. Open for any endpoint, dependency or model.
- [references/sqlalchemy.md](references/sqlalchemy.md): 2.0 queries, session and transaction scope, async loading, `MappedAsDataclass`, naming, pools, bulk writes, Alembic, query counts, tenant filters. Open for any model, query or migration.
- [references/ai-services.md](references/ai-services.md): parsing model output, stub mode for tests, timeouts and budgets, redaction, tool authorization, retrieval and injection. Open for any code that calls an LLM.
- Asyncio patterns are in `writing-concurrent-code` (`references/python-asyncio.md`); this pack does not repeat them.
- Templates for a new or existing project: `templates/python/` (ruff, pyright, pytest, import-linter, `make check`), installed by `/standards:setup`.
