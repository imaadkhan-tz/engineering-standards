# Style and idioms

Last verified: 2026-11-29. Assumes Python 3.12–3.15, ruff 0.17 (every family below checked with
`ruff linter`), attrs 25.x, Pydantic 2.14.

## Contents
- The ruff baseline: what it is and why these families
- PY-8 No I/O, environment reads or client construction at import time
- PY-9 Timezone-aware datetimes only, UTC inside
- PY-20 Domain values are frozen, slotted dataclasses (or attrs); Pydantic stays at the boundary
- PY-26 `assert` is not validation
- PY-27 Compose; subclass only to specialise; no power features in application code
- Notes: mutable defaults, pathlib, context managers, encoding, 3.15 additions

---

## The ruff baseline
`ruff format` owns formatting, so formatting is never a review comment. `ruff check` runs the curated
set in `templates/python/ruff.toml`:
`E, W, F, I, B, UP, SIM, C4, PT, RUF, S, BLE, DTZ, T20, RET, PL, TRY, PERF, ASYNC, N, ERA, PTH, ARG, G`,
plus `LOG`, `PGH`, `TID` and `FAST`. The ones that matter most for correctness, as opposed to taste:
`B` (mutable defaults, `raise` without `from`), `S` (shell injection, unsafe deserialisation,
`requests` without a timeout), `BLE` (blind `except Exception`), `ASYNC` (blocking calls inside
`async def`), `DTZ` (naive datetimes), `RUF006` (an `asyncio.create_task` whose reference is dropped)
and `TID251` (the template bans the Pydantic v1 API). Each `ignore` in the template carries its
reason; new ignores need one too. Tests relax only `S101` and `PLR2004`. The same ruff version runs
in pre-commit, the Makefile and CI because all three call it through `uv run --locked`.

---

### PY-8 · MUST · Do no I/O, environment reads or client construction at import time
**Why:** A module that connects, reads `os.environ` into globals or builds an SDK client on import
cannot be imported by a test without the real environment, makes startup order matter, and hides
configuration errors until the first request. Agents produce this constantly: `client = OpenAI()` or
`engine = create_engine(os.environ["DATABASE_URL"])` at the top of a module.

**Bad / good:**
```python
# Bad: app/db.py
engine = create_async_engine(os.environ["DATABASE_URL"])   # KeyError on import in every test
http = httpx.AsyncClient()                                  # never closed; bound to no event loop
```
<!-- snippet: py-8-lifespan -->
```python
# Good: construct in one place at startup, pass explicitly (Settings and load_settings: PY-19)
def build_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(settings.database_url.get_secret_value(),
                               pool_size=settings.db_pool_size)

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings = load_settings()                  # validated once; fails fast on bad config
    engine = build_engine(settings)
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as http:
            app.state.deps = Deps(engine=engine, http=http, settings=settings)
            yield
    finally:
        await engine.dispose()                  # also when a later startup step raises
```
`str(settings.database_url)` would pass `'**********'` to the engine; unwrap the secret only at the
call that needs it. With more than two resources, an `AsyncExitStack` keeps the cleanup in order.
Module level is for constants, compiled regexes, `logging.getLogger(__name__)`, type definitions and
pure, cheap objects such as a Pydantic `TypeAdapter`.

**Enforced by:** review; ruff `PLW0603` catches the `global` statements that usually follow. A test
that imports every module with an empty environment catches regressions.

**Doesn't apply when:** a CLI entry-point module wires itself up under `if __name__ == "__main__":`
or inside `main()`, which is runtime, not import time.

**Source:** Google Python Style Guide §3.17 "Main", https://google.github.io/styleguide/pyguide.html#317-main ;
FastAPI "Lifespan Events", https://fastapi.tiangolo.com/advanced/events/

---

### PY-9 · MUST · Use timezone-aware datetimes only; keep UTC inside and convert at the edges
**Why:** Naive datetimes compare and subtract without error and give answers off by the UTC offset,
which surfaces as a billing or expiry bug twice a year at DST changes. `datetime.utcnow()` returns a
naive value that looks like UTC and is deprecated since 3.12.

**Bad / good:**
```python
# Bad
expires = datetime.utcnow() + timedelta(hours=1)    # naive; DeprecationWarning since 3.12
created = datetime.strptime(raw, "%Y-%m-%d %H:%M")  # naive

# Good
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

expires = datetime.now(UTC) + timedelta(hours=1)
local = expires.astimezone(ZoneInfo(user.timezone))  # only for display
```
Persist as `timestamptz` (SQLAlchemy `DateTime(timezone=True)`), serialise as RFC 3339 with an
offset, and inject a clock (`Callable[[], datetime]`) where tests need to control time.

**Enforced by:** ruff `DTZ001`, `DTZ003`, `DTZ005`, `DTZ007` (and the rest of `DTZ`); pyright
`reportDeprecated` flags `utcnow()`; `filterwarnings = error` in pytest turns the deprecation into a
failure.

**Doesn't apply when:** the value is a genuinely local, zone-less concept (a store's opening time,
a birthday). Use `time` or `date`, not a naive `datetime`.

**Source:** `datetime` docs (aware and naive objects; `utcnow` deprecation),
https://docs.python.org/3/library/datetime.html#aware-and-naive-objects

---

### PY-20 · SHOULD · Make domain values frozen, slotted dataclasses (or attrs); keep Pydantic at the boundary
**Why:** When the Pydantic request model is also the domain object, every internal construction pays
for validation and coercion (`"1"` becomes `1` in lax mode), the domain inherits wire concerns
(aliases, `extra`), and an API rename becomes a domain refactor. Mutable value objects get changed
through one reference and surprise another.

**Bad / good:**
```python
# Bad: the wire model travels all the way into the domain and the database
class Order(BaseModel):
    id: int
    lines: list[dict[str, Any]]

# Good: Pydantic parses at the edge; the domain is plain, immutable data
@dataclass(frozen=True, slots=True, kw_only=True)
class OrderLine:
    sku: Sku
    quantity: int
    unit_price: Money

class CreateOrderRequest(BaseModel):          # boundary model (see fastapi-pydantic.md)
    model_config = ConfigDict(extra="forbid")
    lines: Annotated[list[OrderLineIn], Field(min_length=1, max_length=100)]

    def to_domain(self) -> list[OrderLine]: ...
```
`slots=True` removes the per-instance `__dict__`, which also means `functools.cached_property` will not
work on that class. Use attrs (`@frozen`) when you want validators or converters on internal types.

**Enforced by:** review; import-linter's forbidden contract keeps `pydantic` and `fastapi` out of the
domain package (template `importlinter.ini`).

**Doesn't apply when:** the service is a thin CRUD adapter with no domain logic; one model per
direction at the boundary is enough. Don't add a mapping layer with nothing to protect.

**Source:** attrs, "Why not Pydantic?", https://www.attrs.org/en/stable/why.html#pydantic ;
`dataclasses` docs, https://docs.python.org/3/library/dataclasses.html

---

### PY-26 · MUST · Never use `assert` for runtime validation or authorization
**Why:** `python -O` (and `PYTHONOPTIMIZE`) strips every `assert`, so the check vanishes in exactly
the deployments that set it, and the failure is an `AssertionError` that no handler maps to a 4xx.

**Bad / good:**
```python
assert user.is_admin, "forbidden"              # Bad: gone under -O
if not user.is_admin:                          # Good
    raise PermissionDenied(user.id, "orders:refund")
```
**Enforced by:** ruff `S101` outside tests.

**Doesn't apply when:** stating an internal invariant the type checker cannot see, where a failure
means a bug, not bad input (`assert_never`, a post-condition in a hot loop). Tests use `assert` freely.

**Source:** Python reference, "The assert statement",
https://docs.python.org/3/reference/simple_stmts.html#the-assert-statement

---

### PY-27 · SHOULD · Compose objects; subclass only to specialise an abstract type; keep power features out of application code
**Why:** Subclassing to share code couples the child to every implementation detail of the parent;
a base-class change breaks children in ways no test of the base class shows. Metaclasses,
`__getattr__` forwarding, monkeypatching and `exec` defeat the type checker and the reader.

**Bad / good:**
```python
# Bad: inheritance for reuse
class AuditedOrderRepo(PostgresOrderRepo):
    def save(self, order: Order) -> None:
        super().save(order)
        self._audit(order)

# Good: compose behind the Protocol the caller already depends on
@dataclass(frozen=True, slots=True)
class AuditedOrders:
    inner: OrderRepository
    audit: AuditLog

    def save(self, order: Order) -> None:
        self.inner.save(order)
        self.audit.record("order.saved", order.id)
```
Two kinds of subclassing are fine: implementing an abstract type (an ABC or a `Protocol`) and
specialising a framework class that is designed for it (`Exception`, a SQLAlchemy `DeclarativeBase`).

**Enforced by:** review; pyright strict reports the `Any` that `__getattr__` tricks produce.

**Doesn't apply when:** you are writing a framework or library whose public API is meant to be
subclassed or needs a metaclass, and you document that contract.

**Source:** Hynek Schlawack, "Subclassing in Python Redux", https://hynek.me/articles/python-subclassing-redux/ ;
Google Python Style Guide §2.19 "Power Features", https://google.github.io/styleguide/pyguide.html#219-power-features

---

## Notes

**Secrets in the stdlib.** The rule is `securing-boundaries`, SEC-10. In Python: compare signatures and
tokens with `hmac.compare_digest` (never `==`, which returns at the first differing byte), generate
them with `secrets.token_urlsafe(32)` (never `random`, ruff `S311`), and give HMAC-SHA256 keys at
least 32 random bytes; RFC 2104 discourages keys shorter than the hash output.

**Mutable defaults.** `def f(x=[])`, a dataclass field defaulting to a call, a mutable class
attribute on a model, and a `ContextVar` with a mutable default all share one object across calls.
Ruff covers them: `B006`, `RUF009`, `RUF012`, `B039`. Use `None` plus construction inside, or
`field(default_factory=list)`.

**Paths and files.** `pathlib.Path` over `os.path` (ruff `PTH`). On a floor below 3.15, pass
`encoding="utf-8"` to every `open()`/`read_text()`: before PEP 686 the default is the locale encoding,
which differs between a developer's machine and a container. Run with `-X warn_default_encoding` to
find offenders.

**Resources.** Every client, session, lock and file lives in a `with`/`async with`. A set decided at
runtime goes in `contextlib.ExitStack` / `AsyncExitStack`, so a failure halfway through still closes
what was opened.

**f-strings, except in two places.** Log calls take structured fields, not f-strings (ruff `G004`; see
`instrumenting-code`). SQL takes bound parameters, never interpolation (ruff `S608`; see
`sqlalchemy.md`).

**3.15 changes some advice.**
- `MISSING = sentinel("MISSING")` (PEP 661) replaces `_MISSING = object()` for "argument not given"
  defaults; it has a readable repr and works in annotations (`value: int | MISSING = MISSING`) with `is` narrowing. Keep `object()` while the
  floor is below 3.15.
- `frozendict` (PEP 814) is the immutable mapping for frozen dataclass fields and module constants,
  replacing `types.MappingProxyType` wrappers.
- `lazy import x` (PEP 810) defers a module's import to first use. Use it for CLI start-up time and
  heavy optional dependencies. It does not make import-time side effects acceptable (PY-8), and it
  moves an `ImportError` from start-up to first use, so keep critical imports eager.
- UTF-8 mode is on by default (PEP 686), so the `encoding=` note above is mostly unnecessary once
  the floor is 3.15. UTF-8 mode can still be turned off (`PYTHONUTF8=0`, `-X utf8=0`), so keep an
  explicit `encoding="utf-8"` in libraries and wherever a file format requires UTF-8.
