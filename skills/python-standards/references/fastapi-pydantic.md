# FastAPI and Pydantic in production

Last verified: 2026-11-29. Assumes FastAPI 0.165 (≥ 0.121 for `Depends(scope=...)`), Pydantic 2.14
(≥ 2.11 for `validate_by_name`/`serialize_by_alias`), pydantic-settings 2.16, Starlette and uvicorn
current. Snippets marked `<!-- snippet: ... -->` are executed by `make snippets` against these
versions; the rest are excerpts that assume the surrounding app.

## Contents
- PY-1 Pydantic v2 APIs only
- PY-2 Input models forbid unknown fields and bound every value
- PY-3 An `async def` endpoint never blocks
- PY-4 Commit the unit of work before the response is sent
- PY-13 Every endpoint declares a response model; never return ORM entities
- PY-18 Ports are `Protocol`s, built at startup and injected through `Depends`
- PY-19 Settings through pydantic-settings, validated once at startup, secrets as `SecretStr`
- PY-31 Work that must survive a restart goes to a durable queue, not `BackgroundTasks`
- PY-32 Below the router, raise domain exceptions; map them to RFC 9457 in one handler
- Notes: lifespan, wire naming, parsing speed, workers, health and shutdown

---

### PY-1 · MUST · Use Pydantic v2 APIs only
**Why:** Most Pydantic code in training data is v1, so agents still write `@validator`,
`@root_validator`, `class Config`, `.dict()` and `.parse_obj()`. In v2 these import and mostly run,
emitting deprecation warnings that nobody sees, and the semantics moved: `pre=True` became
`mode="before"`, `always=True` became `validate_default=True` on the field, and `each_item=True` has
no direct equivalent. A mechanically ported validator can quietly stop running on the values it was
written for.

**Bad / good:**
```python
# Bad (v1)
class CreateOrder(BaseModel):
    customer_ref: str

    class Config:
        extra = "forbid"

    @validator("customer_ref")
    def strip(cls, v): return v.strip()

payload = order.dict()
```
<!-- snippet: py-1-create-order -->
```python
# Good (v2)
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class CreateOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_ref: Annotated[str, Field(min_length=1, max_length=64)]
    lines: Annotated[list[OrderLineIn], Field(min_length=1, max_length=100)]

    @field_validator("customer_ref", mode="before")   # v1's pre=True: runs before min_length
    @classmethod
    def strip_ref(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def unique_skus(self) -> Self:
        if len({line.sku for line in self.lines}) != len(self.lines):
            raise ValueError("duplicate sku in lines")
        return self
```
A `@field_validator` in its default `mode="after"` runs after the field's own constraints, so a
`.strip()` there turns `" "` into `""` after `min_length=1` has already passed. Normalise in
`mode="before"`, as above; for plain stripping, `StringConstraints(strip_whitespace=True,
min_length=1, max_length=64)` does the same declaratively.

Map of the renames: `.dict()` → `.model_dump()`, `.json()` → `.model_dump_json()`, `.parse_obj()` →
`.model_validate()`, `.parse_raw()` → `.model_validate_json()`, `.copy()` → `.model_copy()`,
`orm_mode` → `from_attributes`, `Config` → `model_config = ConfigDict(...)`, `__root__` → `RootModel`.

**Enforced by:** ruff `TID251` with the banned-api entries in `templates/python/ruff.toml`
(`pydantic.validator`, `pydantic.root_validator`, `pydantic.v1`); pyright `reportDeprecated` flags
`@validator` and the v1 methods (Pydantic marks them `@deprecated`; checked on 2.14);
`filterwarnings = error` turns the runtime `PydanticDeprecatedSince20` warning into a test failure.

**Doesn't apply when:** a pinned dependency still requires v1 models. Isolate them behind
`pydantic.v1` in one adapter module with a dated removal note, and keep the ban everywhere else.

**Source:** Pydantic migration guide, https://docs.pydantic.dev/latest/migration/ ; validators,
https://docs.pydantic.dev/latest/concepts/validators/

---

### PY-2 · MUST · Make input models forbid unknown fields and bound every string, collection and number
**Why:** Pydantic's default `extra="ignore"` drops unknown fields silently, so a client's typo
(`"quantiy"`) becomes a default value, and a model reused for updates becomes a mass-assignment hole
the day someone adds `is_admin`. Unbounded `str` and `list` fields accept a 50 MB string or a
million-item list and push the cost into the database, the logs and the LLM bill.

**Bad / good:**
```python
# Bad
class OrderLineIn(BaseModel):
    sku: str
    quantity: int
    note: str | None = None

# Good
Sku = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Z0-9-]+$")]

class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")      # one base for every request model

class OrderLineIn(InputModel):
    sku: Sku
    quantity: Annotated[int, Field(gt=0, le=1_000)]
    unit_price: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
    note: Annotated[str | None, Field(max_length=500)] = None
```
Reuse constrained aliases (`Sku`, `Email`, `PageSize`) instead of repeating `Field(...)`. Path and
query parameters get the same treatment: `limit: Annotated[int, Query(ge=1, le=100)] = 20`.

**Enforced by:** review; the `security-reviewer` agent; an API test that posts an unknown field and
asserts 422.

**Doesn't apply when:** the model parses a third-party payload you don't control (a webhook from a
provider that adds fields). Use `extra="ignore"` there, deliberately, with a comment, and still bound
the fields you read.

**Source:** Pydantic configuration (`extra`), https://docs.pydantic.dev/latest/api/config/ ; OWASP
Mass Assignment Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Mass_Assignment_Cheat_Sheet.html ;
see `securing-boundaries`, SEC-2

---

### PY-3 · MUST · Never block inside an `async def` endpoint; a sync-only dependency means a `def` endpoint
**Why:** FastAPI runs `async def` endpoints on the event loop and plain `def` endpoints in a thread
pool. One `requests.get`, sync SQLAlchemy call or `boto3` call inside `async def` stalls every
request on that worker for its duration; under load, p99 latency climbs and health checks time out,
so the orchestrator restarts healthy pods. It is the most common FastAPI production incident and
it passes every functional test.

**Bad / good:**
```python
# Bad: sync client on the loop
@router.get("/rates")
async def rates() -> RatesOut:
    return RatesOut.model_validate(requests.get(RATES_URL, timeout=5).json())

# Good, option 1: async all the way down, client from the lifespan
@router.get("/rates")
async def rates(http: Http) -> RatesOut:
    resp = await http.get(RATES_URL)
    return RatesOut.model_validate_json(resp.content)

# Good, option 2: the dependency is sync-only, so the endpoint is `def`
@router.get("/report")
def report(s3: S3Client) -> ReportOut:
    return build_report(s3)
```
`def` endpoints share AnyIO's thread limiter (40 threads by default) with every
`run_in_threadpool` call, so a slow sync dependency can still exhaust the pool; that is a capacity
setting to size, not a reason to go back to `async def`. Patterns for offloading and client
lifetimes are in `writing-concurrent-code`, CONC-1.

**Enforced by:** ruff `ASYNC210`, `ASYNC230`, `ASYNC251` (the visible cases); review for sync SDKs and
drivers inside `async def`; `PYTHONASYNCIODEBUG=1` in a load test.

**Doesn't apply when:** the sync call is genuinely CPU-trivial and does no I/O (pure computation
over a few items).

**Source:** FastAPI, "Concurrency and async / await", https://fastapi.tiangolo.com/async/

---

### PY-4 · MUST · Commit the unit of work before the response is sent
**Why:** By default, the code after `yield` in a FastAPI dependency runs after the response has been
sent. A unit-of-work dependency that commits there returns `201 Created` to the client, then fails to
commit (a constraint violation, a serialization failure, a dropped connection), and the client
believes in a write that never happened. Checked on FastAPI 0.165: with the default scope, a
dependency that raises after `yield` still produces a 200; with `scope="function"`, a 500.

**Bad / good:**
```python
# Bad: default scope="request"; the commit happens after the client already has its 201
async def unit_of_work(deps: DepsDep) -> AsyncGenerator[AsyncSession]:
    async with deps.sessions() as session, session.begin():
        yield session

Session = Annotated[AsyncSession, Depends(unit_of_work)]

# Good: scope="function" (FastAPI >= 0.121) closes the dependency, and so commits, before the
# response is built; a commit failure becomes a 5xx the client can see and retry.
Session = Annotated[AsyncSession, Depends(unit_of_work, scope="function")]
```
The alternative is an explicit commit in the use case (`async with session.begin():` inside the
service method), with the dependency only providing and closing the session. Either way, the
transaction boundary is visible in one place (PY-11), and never spans a call to another service
(`evolving-schemas`, DATA-6).

**Enforced by:** review; an API test that makes the commit fail (a unique-constraint violation) and
asserts a non-2xx status.

**Doesn't apply when:** the dependency yields a resource the response itself still needs (a
streaming response reading from the session). Then commit explicitly before streaming starts.

**Source:** FastAPI, "Dependencies with yield" (scope), https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/ ;
FastAPI 0.121.0 release notes, https://fastapi.tiangolo.com/release-notes/

---

### PY-13 · MUST · Declare a response model for every endpoint, separate from the ORM entity
**Why:** An endpoint annotated `-> dict` or `-> Any`, or returning `order.__dict__`, serialises
whatever the entity holds: password hashes, internal flags, other tenants' foreign keys, and every
column added later. The declared model is also the OpenAPI contract; without it, the contract is
"whatever the code returns today".

**Bad / good:**
```python
# Bad
@router.get("/users/{user_id}")
async def get_user(user_id: int, repo: Users) -> dict[str, Any]:
    return (await repo.get(user_id)).__dict__

# Good: the return annotation is the response model; FastAPI validates and filters through it
class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    display_name: str

@router.get("/users/{user_id}")
async def get_user(user_id: UserId, repo: Users) -> UserOut:
    return UserOut.model_validate(await repo.get(user_id))
```
Use `response_model=` only when the returned object's type differs from what should be serialised;
when it repeats the return annotation, ruff `FAST001` flags it as redundant. Request and response
models are separate classes even when they look alike today.

**Enforced by:** pyright strict (missing return annotations are errors); ruff `FAST001`; review for
`dict[str, Any]`, `Any` or ORM types in endpoint signatures.

**Doesn't apply when:** the endpoint streams bytes or files (`StreamingResponse`, `FileResponse`).

**Source:** FastAPI, "Response Model - Return Type", https://fastapi.tiangolo.com/tutorial/response-model/ ;
see `securing-boundaries`, SEC-2

---

### PY-18 · SHOULD · Type dependencies as `Protocol` ports, build concretes at startup, inject through `Depends`
**Why:** Endpoints that import `boto3`, an SDK client or a module-level repository can only be
tested by patching import paths, which breaks on every refactor and mocks what you don't own. A
`Protocol` port with one constructor function per concrete makes the wiring explicit and lets tests
swap in a fake with `app.dependency_overrides`.

**Bad / good:**
```python
# Bad: the handler reaches for a global and the test patches "app.orders.repo"
from app.db import repo
@router.get("/orders/{order_id}")
async def read_order(order_id: int) -> OrderOut:
    return await repo.get(order_id)

# Good
class OrderRepository(Protocol):
    async def get(self, order_id: OrderId) -> Order: ...

def get_orders(session: Session) -> OrderRepository:
    return SqlOrders(session)

Orders = Annotated[OrderRepository, Depends(get_orders)]

@router.get("/orders/{order_id}")
async def read_order(order_id: OrderId, orders: Orders) -> OrderOut:
    return OrderOut.from_domain(await orders.get(order_id))

# test
app.dependency_overrides[get_orders] = lambda: InMemoryOrders([order])
```
Handlers for non-trivial use cases are plain classes or functions taking ports as arguments, so the
same code runs from an endpoint, a queue consumer and a test without FastAPI.

**Enforced by:** ruff `FAST002` (dependencies declared with `Annotated`); import-linter keeps SDKs out
of the domain and application layers; review.

**Doesn't apply when:** the dependency has one implementation and no I/O (a pure function). Call it
directly; a port for it is ceremony (`designing-modules`, DES-3).

**Source:** FastAPI, "Testing Dependencies with Overrides", https://fastapi.tiangolo.com/advanced/testing-dependencies/ ;
typing, Protocols, https://typing.python.org/en/latest/spec/protocol.html

---

### PY-19 · SHOULD · Load settings once at startup with pydantic-settings; type secrets as `SecretStr`
**Why:** `os.environ.get("TIMEOUT", "5")` scattered across modules means a typo in a variable name
becomes a silent default, a missing secret fails on the first request instead of at deploy, and the
config is undiscoverable. A plain `str` secret ends up in a log line or a `repr` in a traceback.

**Bad / good:**
```python
# Bad
TIMEOUT = float(os.environ.get("ORDERS_TIMOUT", "5"))      # typo: always 5
DB_URL = os.environ["DATABASE_URL"]                          # read at import (PY-8)
```
<!-- snippet: py-19-settings -->
```python
# Good: app/settings.py
import os
from typing import Annotated, Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ORDERS_", extra="forbid")

    database_url: SecretStr
    db_pool_size: Annotated[int, Field(ge=1, le=50)] = 10
    http_timeout_seconds: Annotated[float, Field(gt=0, le=60)] = 5.0
    llm_mode: Literal["live", "stub"] = "live"

def load_settings() -> Settings:
    """Call once, in the lifespan: a missing, invalid or unknown ORDERS_* variable fails startup."""
    prefix = Settings.model_config.get("env_prefix", "").upper()
    known = {prefix + name.upper() for name in Settings.model_fields}
    unknown = sorted(k for k in os.environ if k.upper().startswith(prefix) and k.upper() not in known)
    if unknown:  # names only: the values may be secrets
        raise RuntimeError(f"unknown settings variables: {', '.join(unknown)}")
    return Settings()  # pyright: ignore[reportCallIssue]  # values are read from ORDERS_* env vars
```
`SecretStr` prints as `'**********'`; call `.get_secret_value()` only where the secret is used.
`extra="forbid"` rejects unknown keys in a `.env` file and in constructor arguments, but the
environment source reads only the variables that match a field, so a typo in a real environment
variable (`ORDERS_HTTP_TIMOUT_SECONDS=10`) is ignored and the default wins. The prefix check in
`load_settings` turns that typo into a startup error. Extend `known` if you use `validation_alias`
or `env_nested_delimiter`.

**Enforced by:** review for `os.environ`/`os.getenv` outside the settings module; the prefix check
in `load_settings`; ruff `PLW1508` catches the related bug of a non-string `os.getenv` default.

**Doesn't apply when:** a value legitimately changes at runtime (feature flags, per-tenant config).
That comes from a flag service or the database, not from settings.

**Source:** pydantic-settings, https://docs.pydantic.dev/latest/concepts/pydantic_settings/ ;
`SecretStr`, https://docs.pydantic.dev/latest/api/types/#pydantic.types.SecretStr

---

### PY-31 · SHOULD · Send work that must survive a restart to a durable queue, not `BackgroundTasks`
**Why:** `BackgroundTasks` run in the same process after the response. A deploy, an OOM kill or a
scale-in drops them with no record: the confirmation email never goes, the webhook is never sent, and
nothing retries. They also compete with requests for the same worker.

**Bad / good:**
```python
# Bad: lost on restart, no retry, no visibility
@router.post("/orders", status_code=201)
async def create(body: CreateOrderIn, tasks: BackgroundTasks, uow: Session) -> OrderOut:
    order = await place_order(uow, body)
    tasks.add_task(send_confirmation, order.id)
    return OrderOut.from_domain(order)

# Good: the event is written in the same transaction as the order (outbox); a worker delivers it
async def place_order(uow: AsyncSession, body: CreateOrderIn) -> Order:
    order = Order.from_request(body)
    uow.add(order)
    uow.add(OutboxEvent.order_placed(order))
    return order
```
**Enforced by:** review.

**Doesn't apply when:** losing the work is acceptable and stated (warming a cache, a best-effort
metric). Then `BackgroundTasks` is fine.

**Source:** FastAPI, "Background Tasks" (recommends bigger tools such as Celery for heavy work),
https://fastapi.tiangolo.com/tutorial/background-tasks/ ; transactional outbox, see
`building-reliable-services`, REL-8

---

### PY-32 · SHOULD · Below the router, raise domain exceptions; map them to RFC 9457 problem details in one handler
**Why:** Agents raise `HTTPException(404)` from services and repositories, which ties the domain to
HTTP, makes the same code unusable from a queue consumer, and scatters status-code decisions across
the codebase. FastAPI's default bodies (`{"detail": ...}`, and its own 422 shape) are not problem
details, so clients get two error formats.

**Bad / good:**
```python
# Bad: in services/orders.py
raise HTTPException(status_code=404, detail="order not found")

# Good: the domain raises its own type (see handling-errors, ERR-4 for the hierarchy)
raise OrderNotFound(order_id)

# One handler in the app factory
@app.exception_handler(AppError)
async def problem(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        media_type="application/problem+json",
        content={"type": f"https://errors.example.com/{exc.code}", "title": exc.title,
                 "status": exc.status, "code": exc.code, "instance": request.url.path},
    )
# Register handlers for RequestValidationError and for unhandled Exception too, so every error,
# including 422 and 500, has the same shape and no stack trace leaves the process.
```
**Enforced by:** review; an import-linter forbidden contract can keep `fastapi` out of the domain and
application packages.

**Doesn't apply when:** the code is the HTTP adapter itself (a router-level guard, an auth
dependency); raising `HTTPException` there is fine.

**Source:** RFC 9457, https://www.rfc-editor.org/rfc/rfc9457 ; FastAPI, "Handling Errors",
https://fastapi.tiangolo.com/tutorial/handling-errors/ ; see `designing-apis`, API-4

---

## Notes

**Lifespan.** Engines, HTTP clients and SDK clients are created in the `lifespan` context manager and
closed when it exits (PY-8). Annotate it `-> AsyncGenerator[None]`, imported from `collections.abc`:
typeshed now deprecates `-> AsyncIterator[...]` on `@asynccontextmanager`, and pyright strict
reports it.

**Wire naming.** The rule is `designing-apis`, API-13. In Pydantic, one base model does it:
```python
class WireModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True,
                              validate_by_alias=True, serialize_by_alias=True)
```
`serialize_by_alias=True` (Pydantic ≥ 2.11) removes the need to remember `by_alias=True` on every
`model_dump`. Domain objects stay snake_case.

**Parsing speed.** Validate raw bytes with `Model.model_validate_json(body)`; it skips building
Python dicts first. Build a `TypeAdapter` once at module level and reuse it; constructing one per
call rebuilds the validator.

**Workers.** In containers, run one uvicorn process per container and scale with replicas, or set
`--workers` deliberately; never rely on a dev server. Set `--timeout-graceful-shutdown` below the
orchestrator's grace period, and keep-alive (`--timeout-keep-alive`) above the load balancer's idle
timeout so the server never closes a connection the balancer is about to reuse. `--limit-concurrency`
gives early 503s instead of a growing queue (REL-3).

**Health.** `/livez` checks only that the process can answer; `/readyz` checks what this instance
needs to serve (its pool can reach the database). On SIGTERM, fail readiness first, then drain.
The rules are `building-reliable-services`, REL-5 and REL-13.
