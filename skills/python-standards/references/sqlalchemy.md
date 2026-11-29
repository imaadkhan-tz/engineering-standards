# SQLAlchemy and Alembic

Last verified: 2026-11-28. Assumes SQLAlchemy 2.1 (2.0 patterns unless noted), Alembic 1.20,
Python 3.12+. The snippets were run on SQLAlchemy 2.1.9 with aiosqlite; use your production engine
(Postgres) in real tests (`testing.md`, PY-30).

Schema change safety, isolation, N+1 policy and tenancy are in `evolving-schemas` (DATA-1 to
DATA-12). This file is how to do them in SQLAlchemy.

## Contents
- PY-11 2.0-style queries; one session per unit of work; the transaction opens at the use-case layer
- PY-12 In async code, relationships are `lazy="raise"`, loaded explicitly, and `expire_on_commit=False`
- PY-33 Consider `MappedAsDataclass` so defaults apply at construction
- Notes: naming convention, pools, bulk writes, bound parameters, Alembic, counting queries, tenant filters

---

### PY-11 · MUST · Write 2.0-style queries, use one session per unit of work, and open the transaction at the use-case layer
**Why:** The legacy `session.query()` API is what most training data contains; it is untyped and
mixes styles in one codebase. A module-level or shared session leaks identity-map state between
requests and is not safe across threads or tasks. Repositories that call `commit()` themselves make
a two-step use case non-atomic: step one commits, step two fails, and the data is half-written.

**Bad / good:**
```python
# Bad
session = SessionLocal()                                     # global, shared by every request
class OrderRepo:
    def add(self, order: Order) -> None:
        session.add(order)
        session.commit()                                     # each repo call is its own transaction
orders = session.query(Order).filter(Order.status == "open").all()

# Good
class SqlOrders:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def open_for(self, customer_id: CustomerId) -> Sequence[Order]:
        stmt = select(Order).where(Order.customer_id == customer_id, Order.status == "open").limit(100)
        return (await self._session.scalars(stmt)).all()

    def add(self, order: Order) -> None:
        self._session.add(order)                             # no commit here

async def place_order(sessions: async_sessionmaker[AsyncSession], cmd: PlaceOrder) -> OrderId:
    async with sessions() as session, session.begin():      # one unit of work, one transaction
        orders, stock = SqlOrders(session), SqlStock(session)
        await stock.reserve(cmd.lines)
        order = Order.from_command(cmd)
        orders.add(order)
    return OrderId(order.id)
```
In FastAPI the session usually comes from a yield dependency; see PY-4 for when it commits.

**Enforced by:** review; the `data-reviewer` agent. (Ruff's banned-api cannot see `session.query()`,
because it is a method call, not an import.)

**Doesn't apply when:** a script or migration performs one statement; `with engine.begin() as conn:`
is the whole unit of work.

**Source:** SQLAlchemy, "Session Basics: When do I construct a Session, when do I commit it?",
https://docs.sqlalchemy.org/en/21/orm/session_basics.html#session-faq-whentocreate ; ORM querying
guide, https://docs.sqlalchemy.org/en/21/orm/queryguide/index.html

---

### PY-12 · MUST · In async code, make relationships `lazy="raise"`, load them explicitly, and set `expire_on_commit=False`
**Why:** Async SQLAlchemy cannot lazy-load on attribute access: touching an unloaded relationship
raises `MissingGreenlet` deep inside a template or serializer, far from the query that should have
loaded it. With sync code it "works" as an N+1. After `commit()`, the default `expire_on_commit=True`
expires every attribute, so returning the object you just saved triggers the same error.

**Bad / good:**
```python
# Bad
class Order(Base):
    lines: Mapped[list["OrderLine"]] = relationship()        # lazy="select": N+1, or MissingGreenlet
sessions = async_sessionmaker(engine)                        # expire_on_commit=True

# Good
class Order(Base):
    lines: Mapped[list["OrderLine"]] = relationship(lazy="raise")

sessions = async_sessionmaker(engine, expire_on_commit=False)

stmt = select(Order).where(Order.id == order_id).options(selectinload(Order.lines))
```
`lazy="raise"` turns a missing eager load into an immediate, clear `InvalidRequestError` at the
access site in tests. Use `selectinload` for collections and `joinedload` for many-to-one.
SQLAlchemy 2.1 moved `greenlet` into the `asyncio` extra: depend on `sqlalchemy[asyncio]`.

**Enforced by:** review; `data-reviewer`; a query-count assertion on the endpoint (Notes).

**Doesn't apply when:** the code is sync and the relationship is genuinely accessed rarely; keep
`lazy="select"` there, but still assert query counts on hot paths (DATA-7).

**Source:** SQLAlchemy asyncio extension, "Preventing Implicit IO when Using AsyncSession",
https://docs.sqlalchemy.org/en/21/orm/extensions/asyncio.html#preventing-implicit-io-when-using-asyncsession ;
What's new in 2.1, https://docs.sqlalchemy.org/en/21/changelog/migration_21.html

---

### PY-33 · MAY · Map entities with `MappedAsDataclass` so defaults apply at construction
**Why:** With a plain declarative model, `Order(customer_id=1).status` is `None` until a flush applies
the column default, so a fake repository in a test returns objects that differ from real rows, and
domain logic that reads `status` before flush sees `None`. `MappedAsDataclass` generates a typed
`__init__` and applies Python-side defaults at construction.

**Bad / good:**
```python
# Without: status is None until flush; the constructor accepts any keyword
class Order(Base):
    status: Mapped[str] = mapped_column(default="pending")

# With
class Base(MappedAsDataclass, DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)

class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    customer_id: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default_factory=lambda: datetime.now(UTC))
    lines: Mapped[list["OrderLine"]] = relationship(lazy="raise", default_factory=list)

Order(customer_id=1).status   # "pending", before any flush
```
**Enforced by:** review; pyright strict checks the generated `__init__`.

**Doesn't apply when:** the code base already uses plain declarative mapping widely; switching is a
large mechanical change with ordering constraints (fields with defaults after fields without). Also
note 2.1 stopped populating implicit defaults into `__dict__`; read the 2.1 migration notes first.

**Source:** SQLAlchemy, "Declarative Dataclass Mapping",
https://docs.sqlalchemy.org/en/21/orm/dataclasses.html

---

## Notes

**Naming convention.** Set `MetaData(naming_convention=...)` before the first migration so every
index and constraint gets a deterministic name that Alembic can later drop or alter:
```python
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
```

**Pools.** One engine per process, created in the lifespan (PY-8). Size `pool_size + max_overflow`
times the number of processes against the database's `max_connections` (and the pooler's limits);
set `pool_pre_ping=True` and `pool_recycle` below the server's or load balancer's idle timeout.
Sizing guidance is `optimizing-performance`, PERF-4.

**Bulk writes.** `await session.execute(insert(OrderLine), [{"order_id": 1, "sku": "A"}, ...])` uses
2.0's batched "insertmanyvalues"; a loop of `session.add()` builds an object per row and flushes in
ORM order.

**Bound parameters.** `text("select * from orders where id = :id")` with `{"id": order_id}`; never
an f-string into `text()` (ruff `S608`; `securing-boundaries`, SEC-3).

**Alembic.** Autogenerate is a draft (DATA-8): it misses renames (it emits drop plus add), server
defaults, enum value changes and some index types. Read every generated file, add `lock_timeout` and
`CONCURRENTLY` where DATA-2 requires them, and run migrations from the pipeline, not at app start.

**Counting queries (DATA-7).** Assert the statement count on hot paths so an N+1 fails a test:
```python
@contextmanager
def count_queries(engine: Engine) -> Generator[list[str]]:
    statements: list[str] = []
    def record(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)

with count_queries(engine.sync_engine) as q:      # .sync_engine for an AsyncEngine
    await list_orders(session, customer_id)
assert len(q) == 2                                 # orders + one selectin for lines, at any row count
```
(Annotate `@contextmanager` functions `-> Generator[...]`; typeshed deprecates `-> Iterator[...]`
there and pyright strict reports it.)

**Tenant filters (DATA-10).** Put the filter in one place instead of trusting every query to
remember it. A `do_orm_execute` listener adds `with_loader_criteria` to every ORM select:
<!-- snippet: data-10-tenant-filter -->
```python
class TenantScoped(MappedAsDataclass):
    tenant_id: Mapped[int] = mapped_column(index=True)

@event.listens_for(Session, "do_orm_execute")
def _tenant_filter(state: ORMExecuteState) -> None:
    if state.is_select and not state.execution_options.get("all_tenants", False):
        tenant = state.session.info["tenant_id"]          # KeyError, not a silent "all tenants"
        state.statement = state.statement.options(
            with_loader_criteria(TenantScoped, lambda cls: cls.tenant_id == tenant, include_aliases=True))
```
This listener covers ORM selects; add `state.is_update or state.is_delete` to cover ORM-enabled bulk
statements. It fails closed: any select through the session without `tenant_id` in `session.info`
raises, including a `select(1)` health check and a lookup in a global table. Those opt out by name,
`select(Country).execution_options(all_tenants=True)`, so every unscoped query is greppable.
`with_loader_criteria` filters mapped classes only: a Core `Table` selected through the session
(`select(orders_table)`) comes back unfiltered, and `text()` or `connection.execute` never reach the
listener. Keep tenant tables mapped and keep the negative test from DATA-10 (tenant A cannot read
tenant B's row).
