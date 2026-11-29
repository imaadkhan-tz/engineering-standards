# Data rules: full entries

Last verified: 2026-11-29. Assumes PostgreSQL 15+ (PG18 noted where it changes advice), SQLAlchemy 2.x,
Alembic 1.x, EF Core 10 with Npgsql, Python 3.12+.

## Contents
- DATA-1 Expand and contract
- DATA-2 Lock-safe DDL
- DATA-3 Batched, resumable backfills
- DATA-4 Constraints in the database
- DATA-5 Indexes verified with EXPLAIN; keyset pagination
- DATA-6 Short transactions, no network calls, no lost updates
- DATA-7 N+1 is a defect
- DATA-8 Generated migrations are drafts; the pipeline applies them
- DATA-9 Isolation levels and write skew
- DATA-10 Tenant filter on every query
- DATA-11 Postgres types and idioms
- DATA-12 Tested restores
- DATA-13 Read-your-writes and replica routing
- DATA-14 Deletes reach every copy

---

### DATA-1 · MUST · Change schemas by expand and contract, so versions N and N+1 both work at every step
**Why:** In a rolling deploy, old and new application versions run against the same schema for minutes.
A rename, type change, drop or new `NOT NULL` column shipped with the code that needs it breaks whichever
version doesn't match, and rolling back the code doesn't roll back the schema.

**Bad / good:**
```python
# Bad: one migration, same release as the code that reads "email_address".
op.alter_column("users", "email", new_column_name="email_address")

# Good: separate releases.
# R1 expand:   add nullable email_address; code writes both, reads email.
# R2 backfill: batched job copies email -> email_address wherever they differ (DATA-3).
# R3 switch:   code reads email_address, still writes both.
# R4 contract: email made nullable, then code stops writing it; a later migration drops it.
op.add_column("users", sa.Column("email_address", sa.Text(), nullable=True))
```
Full sequences, including the trigger-based variant and EF Core, are in [expand-contract.md](expand-contract.md).

**Enforced by:** squawk `renaming-column`, `changing-column-type`, `ban-drop-column`; `data-reviewer` agent.

**Doesn't apply when:** the table has no running readers or writers (created earlier in the same unreleased
branch), or the team has agreed a maintenance window with the service stopped. Write that down in the PR.

**Source:** Martin Fowler, "Parallel Change", https://martinfowler.com/bliki/ParallelChange.html ; Fowler and
Sadalage, "Evolutionary Database Design", https://martinfowler.com/articles/evodb.html

---

### DATA-2 · MUST · Make every DDL statement lock-safe
**Why:** Most `ALTER TABLE` forms take `ACCESS EXCLUSIVE`. If a long query holds a conflicting lock, the
`ALTER` waits, and every new query on that table queues behind the waiting `ALTER`. A one-millisecond
statement becomes a full outage. Separately, some statements rewrite or scan the whole table while holding
the lock.

**Bad / good:**
```sql
-- Bad
CREATE INDEX ix_orders_customer ON orders (customer_id);
ALTER TABLE orders ADD CONSTRAINT fk_customer FOREIGN KEY (customer_id) REFERENCES customers (id);

-- Good
SET lock_timeout = '3s';          -- give up rather than queue traffic; retry the migration
SET statement_timeout = '15min';  -- bound runaway work
CREATE INDEX CONCURRENTLY ix_orders_customer ON orders (customer_id);  -- outside a transaction
ALTER TABLE orders ADD CONSTRAINT fk_customer FOREIGN KEY (customer_id)
    REFERENCES customers (id) NOT VALID;                 -- brief lock, no scan
ALTER TABLE orders VALIDATE CONSTRAINT fk_customer;     -- SHARE UPDATE EXCLUSIVE, writes continue
```
`NOT NULL` on a populated column: add `CHECK (col IS NOT NULL) NOT VALID`, validate it, then `SET NOT NULL`
(Postgres skips the scan when a valid check proves no nulls), then drop the check. On PG18+ a `NOT NULL`
constraint can itself be added `NOT VALID` and validated. The full statement table is in
[postgres-ddl-safety.md](postgres-ddl-safety.md).

**Enforced by:** squawk (`require-concurrent-index-creation`, `ban-concurrent-index-creation-in-transaction`,
`constraint-missing-not-valid`, `adding-not-nullable-field`, `adding-required-field`, `changing-column-type`,
`renaming-column`, `require-lock-timeout`, `require-statement-timeout`) in CI over migration SQL; `guard_destructive` hook for destructive SQL.

**Doesn't apply when:** the table is new in this release or provably tiny and cold. A `lock_timeout` still costs
nothing, so keep it.

**Source:** PostgreSQL docs, "ALTER TABLE" (lock levels, rewrites, `NOT VALID`),
https://www.postgresql.org/docs/current/sql-altertable.html ; GoCardless, "Zero-downtime Postgres migrations:
the hard parts", https://gocardless.com/blog/zero-downtime-postgres-migrations-the-hard-parts/ ; squawk rules,
https://squawkhq.com/docs/rules

---

### DATA-3 · MUST · Run backfills as batched, throttled, resumable jobs outside the schema migration
**Why:** A single `UPDATE` over millions of rows holds row locks for its whole duration, generates a burst of WAL
that lags replicas, and if it fails at 90% it rolls back everything and starts again. Inside a migration it
also blocks the deploy.

**Bad / good:**
<!-- snippet: data-3-backfill -->
```python
# Bad: inside the Alembic migration
op.execute("UPDATE users SET email_address = email")

# Good: a job keyed on the primary key, committing per batch, safe to re-run.
def backfill(session_factory, batch: int = 5_000, pause_s: float = 0.2) -> None:
    last_id = 0
    while True:
        with session_factory.begin() as s:
            ids = s.scalars(
                select(User.id)
                .where(User.id > last_id, User.email_address.is_distinct_from(User.email))
                .order_by(User.id).limit(batch)
            ).all()
            if not ids:
                return
            s.execute(update(User).where(User.id.in_(ids)).values(email_address=User.email))
        last_id = ids[-1]
        time.sleep(pause_s)  # throttle; watch replica lag and p99 while it runs
```
The `IS DISTINCT FROM` predicate makes it resumable and idempotent, and it also repairs rows that an old replica
changed after a new one had written both columns; an `IS NULL` predicate skips those. The keyset on `id` keeps
each batch an index range scan. Start it once no old writer remains, and finish with the reconciliation query in
[expand-contract.md](expand-contract.md).

**Enforced by:** review; `data-reviewer` agent flags unbounded `UPDATE`/`DELETE` in migration files.

**Doesn't apply when:** the table is small enough that the update finishes in well under your `lock_timeout`
budget (measure it on a production-sized copy).

**Source:** GoCardless (above); `strong_migrations` "Backfilling data",
https://github.com/ankane/strong_migrations#backfilling-data

---

### DATA-4 · MUST · Enforce invariants with database constraints, not only application checks
**Why:** "Check whether the email exists, then insert" passes for two concurrent requests and creates a duplicate.
Application validation can't see other transactions; constraints can. They also protect against every other
writer: scripts, backfills, other services, a future bug.

**Bad / good:**
```python
# Bad: race between the check and the insert.
if not session.scalar(select(User).where(User.email == email)):
    session.add(User(email=email))
```
<!-- snippet: data-4-constraint-violation -->
```python
# Good: the database decides; the code maps that one named constraint to a domain error.
class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_users_tenant_email"),
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    email: Mapped[str]

def register(session: Session, tenant_id: int, email: str) -> User:
    user = User(tenant_id=tenant_id, email=email)
    session.add(user)
    try:
        session.flush()
    except IntegrityError as err:
        # psycopg 3 names the violated constraint. A foreign key, NOT NULL or CHECK failure is not "taken".
        if getattr(getattr(err.orig, "diag", None), "constraint_name", None) == "uq_users_tenant_email":
            raise EmailTaken(email) from err
        raise
    return user
```
```csharp
// .NET: an exception filter on the Npgsql error; everything else propagates.
catch (DbUpdateException ex) when (ex.InnerException is PostgresException
    { SqlState: PostgresErrorCodes.UniqueViolation, ConstraintName: "uq_users_tenant_email" })
{
    throw new EmailTakenException(email, ex);
}
```
Name every constraint you map, and map only those names. Catching `IntegrityError` wholesale turns a missing
tenant row or a bad value into "email already taken", and the real bug disappears. Use `INSERT ... ON CONFLICT`
when "insert or reuse" is the intent. Foreign keys, `NOT NULL`, `UNIQUE` (partial
where needed, e.g. `WHERE deleted_at IS NULL`) and `CHECK` cover most invariants; exclusion constraints cover
non-overlapping ranges.

**Enforced by:** review; `data-reviewer` agent.

**Doesn't apply when:** the invariant spans services or databases. Then it needs a saga or reconciliation job,
and the PR should say which.

**Source:** Kleppmann, *Designing Data-Intensive Applications*, ch. 7 and 9; PostgreSQL docs, "Constraints",
https://www.postgresql.org/docs/current/ddl-constraints.html

---

### DATA-5 · SHOULD · Index for real access patterns, verified with EXPLAIN (ANALYZE, BUFFERS)
**Why:** Indexes added by intuition are often unused (wrong column order, a function on the column, an implicit
cast) while the real access path does a sequential scan. Deep `OFFSET` pages read and discard every skipped
row, so page 5,000 costs 5,000 pages of work.

**Bad / good:**
```sql
-- Bad: separate single-column indexes; function defeats the index; deep offset.
SELECT * FROM orders WHERE lower(status) = 'open' AND tenant_id = $1
ORDER BY created_at DESC OFFSET 100000 LIMIT 50;

-- Good: composite index, equality columns first, then the sort/range column; keyset pagination.
CREATE INDEX CONCURRENTLY ix_orders_tenant_status_created
    ON orders (tenant_id, status, created_at DESC, id DESC);
SELECT id, total, created_at FROM orders
WHERE tenant_id = $1 AND status = 'open'
  AND (created_at, id) < ($2, $3)          -- the last row of the previous page
ORDER BY created_at DESC, id DESC LIMIT 50;
```
Run `EXPLAIN (ANALYZE, BUFFERS)` on data with production-like size and distribution. Read the buffer counts,
not only the timing, since a warm cache hides I/O. Postgres doesn't index foreign key columns automatically;
index the ones you join or cascade-delete on.

**Enforced by:** review; `data-reviewer` agent; `pg_stat_statements` and `auto_explain` in production.

**Doesn't apply when:** tables that are small by design (enums, settings), or admin paths where a scan is fine.
Every index costs write throughput, so don't add one without a query that uses it.

**Source:** Markus Winand, *Use The Index, Luke*, https://use-the-index-luke.com/ and "No Offset",
https://use-the-index-luke.com/no-offset ; PostgreSQL docs, "Using EXPLAIN",
https://www.postgresql.org/docs/current/using-explain.html

---

### DATA-6 · MUST · Keep transactions short and free of network calls; protect every read-modify-write
**Why:** A transaction that spans an HTTP call, a broker publish or an LLM call holds row locks and a pooled
connection for as long as the remote side takes, and the remote side doesn't roll back with you. Under load this
exhausts the pool and stalls unrelated requests. Separately, read-then-write under Read Committed loses updates
when two requests interleave.

**Bad / good:**
```python
# Bad: remote call inside the transaction; lost update on balance.
with session.begin():
    acct = session.get(Account, account_id)
    psp.charge(acct.card, amount)          # seconds, holding locks; not rolled back on failure
    acct.balance -= amount                 # concurrent request overwrites this

# Good: atomic update in a short transaction; the side effect goes through an outbox (REL-8).
with session.begin():
    result = session.execute(
        update(Account).where(Account.id == account_id, Account.balance >= amount)
        .values(balance=Account.balance - amount)
    )
    if result.rowcount != 1:
        raise InsufficientFunds(account_id)
    session.add(OutboxMessage(topic="charge.requested", key=str(account_id), payload={...}))
```
Fixes for lost updates, in order of preference: atomic `UPDATE ... SET x = x - $1`, `SELECT ... FOR UPDATE`,
a version column checked on write (SQLAlchemy `version_id_col`, EF `IsConcurrencyToken`/`IsRowVersion`). Set
`idle_in_transaction_session_timeout` on the role so a leaked transaction is killed. Details and .NET versions are
in [transactions-and-isolation.md](transactions-and-isolation.md).

**Enforced by:** review; `data-reviewer` agent; a concurrency test with two writers.

**Doesn't apply when:** the "remote" call is to the same database (a stored procedure). Long read-only reporting
transactions belong on a replica or snapshot, not in this rule's scope.

**Source:** Kleppmann, *DDIA*, ch. 7 "Preventing Lost Updates"; PostgreSQL docs, "Transaction Isolation",
https://www.postgresql.org/docs/current/transaction-iso.html ; microservices.io, "Transactional outbox",
https://microservices.io/patterns/data/transactional-outbox.html

---

### DATA-7 · MUST · Treat N+1 queries as defects and assert query counts on hot paths
**Why:** Lazy loading turns a list of 50 orders into 51 queries. It's invisible in dev with five rows and becomes
the top latency contributor in production. Generated code produces it constantly because the loop reads cleanly.

**Bad / good:**
```python
# Bad: one query per order for its lines.
orders = session.scalars(select(Order).where(Order.tenant_id == t).limit(50)).all()
return [OrderOut(id=o.id, lines=[l.sku for l in o.lines]) for o in orders]

# Good: eager-load, and make accidental lazy loads fail loudly.
class Order(Base):
    lines: Mapped[list[Line]] = relationship(lazy="raise")
orders = session.scalars(
    select(Order).where(Order.tenant_id == t).options(selectinload(Order.lines)).limit(50)
).all()
```
```python
# Query-count assertion (pytest + SQLAlchemy events).
@contextmanager
def count_queries(engine: Engine) -> Iterator[list[str]]:
    seen: list[str] = []
    def on_exec(conn, cursor, statement, *args): seen.append(statement)
    event.listen(engine, "before_cursor_execute", on_exec)
    try: yield seen
    finally: event.remove(engine, "before_cursor_execute", on_exec)

def test_list_orders_query_count_is_constant(client, engine, seed_orders):
    seed_orders(3)
    with count_queries(engine) as small: client.get("/orders")
    seed_orders(30)
    with count_queries(engine) as large: client.get("/orders")
    assert len(large) == len(small)
```
```csharp
// EF Core: project instead of Include-then-map; count with a DbCommandInterceptor in tests.
var page = await db.Orders.Where(o => o.TenantId == tenantId)
    .Select(o => new OrderDto(o.Id, o.Lines.Select(l => l.Sku).ToList()))
    .Take(50).ToListAsync(ct);
```
**Enforced by:** query-count tests; SQLAlchemy `lazy="raise"`; `data-reviewer` agent.

**Doesn't apply when:** the per-item query is deliberate and bounded (detail fetch for at most a handful of items),
and the bound is enforced.

**Source:** SQLAlchemy docs, "Relationship Loading Techniques" (`raiseload`, `selectinload`),
https://docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html ; EF Core docs, "Efficient Querying",
https://learn.microsoft.com/ef/core/performance/efficient-querying

---

### DATA-8 · MUST · Treat autogenerated migrations as drafts, and apply migrations from the pipeline
**Why:** Alembic autogenerate can't detect a rename, so it emits drop-and-add and the data is gone. Neither Alembic
nor EF knows about lock levels, `CONCURRENTLY` or batching. Applying migrations from `Program.cs` at startup
gives the app DDL rights it shouldn't have, couples schema rollout to pod restarts, and before EF Core 9 let
several instances migrate concurrently.

**Bad / good:**
```python
# Bad: autogenerated for a renamed attribute, committed unread.
def upgrade():
    op.add_column("users", sa.Column("email_address", sa.String()))
    op.drop_column("users", "email")   # data loss
```
```csharp
// Bad: every replica migrates on boot, with schema-owner credentials.
app.Services.GetRequiredService<AppDbContext>().Database.Migrate();

// Good: build an artifact in CI, apply it as a separate pipeline step with a migration-only identity.
// dotnet ef migrations bundle --output artifacts/efbundle      (or)
// dotnet ef migrations script --idempotent --output artifacts/migrations.sql
// CI also runs: dotnet ef migrations has-pending-model-changes
```
Read every generated migration and the SQL it emits (`alembic upgrade <rev> --sql`, the idempotent script). Fix
renames, add `lock_timeout`, move data changes into a backfill job (DATA-3).

**Enforced by:** review; squawk on the emitted SQL; `data-reviewer` agent; CI step `has-pending-model-changes`.

**Doesn't apply when:** single-instance tools, local dev databases and integration tests, where migrating at startup
is convenient and harmless. EF Core 9+ takes a database-wide lock in `Migrate()`, so concurrency is no longer the
problem there, but privileges and rollout coupling still are.

**Source:** Alembic docs, "What does Autogenerate Detect (and what does it not detect?)",
https://alembic.sqlalchemy.org/en/latest/autogenerate.html#what-does-autogenerate-detect-and-what-does-it-not-detect ;
EF Core docs, "Applying Migrations", https://learn.microsoft.com/ef/core/managing-schemas/migrations/applying

---

### DATA-9 · MUST · Know the isolation level; prevent write skew with locks, constraints or SERIALIZABLE plus retry
**Why:** Postgres defaults to Read Committed. Two transactions can each read "two doctors on call", each remove a
different one, and both commit: the invariant held for each transaction alone and is broken for both together
(write skew). Repeatable Read doesn't prevent it either. Only Serializable, an explicit lock on the rows that
decide the invariant, or a constraint does.

**Bad / good:**
```python
# Bad: invariant "at least one on call" checked by a read, enforced by nothing.
with session.begin():
    if session.scalar(select(func.count()).where(Shift.on_call, Shift.day == d)) > 1:
        session.execute(update(Shift).where(Shift.id == my_id).values(on_call=False))

# Good: SERIALIZABLE with a bounded retry on serialization failure (SQLSTATE 40001).
def run_serializable(fn, attempts: int = 3):
    for attempt in range(attempts):
        try:
            with Session(engine.execution_options(isolation_level="SERIALIZABLE")) as s, s.begin():
                return fn(s)
        except OperationalError as err:
            if getattr(err.orig, "sqlstate", None) != "40001" or attempt == attempts - 1:
                raise
            time.sleep(random.uniform(0, 0.05 * 2**attempt))
```
Retry the whole transaction, including its reads, never only the failing statement. Deadlocks (`40P01`) are retryable
the same way. See [transactions-and-isolation.md](transactions-and-isolation.md) for the anomaly table and the `FOR
UPDATE` alternative.

**Enforced by:** review; a concurrency test that runs the two conflicting transactions in parallel.

**Doesn't apply when:** the invariant fits in a single-row atomic update or a constraint (DATA-4, DATA-6). Prefer those.

**Source:** PostgreSQL docs, "Transaction Isolation" and "Serialization Failure Handling",
https://www.postgresql.org/docs/current/transaction-iso.html , https://www.postgresql.org/docs/current/mvcc-serialization-failure-handling.html ;
Kleppmann, *DDIA*, ch. 7 "Write Skew and Phantoms"; Hermitage, https://github.com/ept/hermitage

---

### DATA-10 · MUST · Filter every query by tenant in multi-tenant systems, and test that the filter holds
**Why:** In shared-schema multi-tenancy, a missing `tenant_id` predicate is a data breach, not a bug. It happens in
the queries that bypass the usual path: raw SQL for a report, a new aggregate, an admin export, a background job
with no request context, a cache keyed without the tenant.

**Bad / good:**
```python
# Bad
def invoice(session, invoice_id: UUID) -> Invoice:
    return session.get_one(Invoice, invoice_id)

# Good: the tenant is a required argument, and the predicate is in the query.
def invoice(session, tenant_id: TenantId, invoice_id: UUID) -> Invoice:
    return session.scalars(
        select(Invoice).where(Invoice.tenant_id == tenant_id, Invoice.id == invoice_id)
    ).one()
```
```csharp
// EF Core global filter, plus an architecture test that every tenant-owned entity has one.
modelBuilder.Entity<Invoice>().HasQueryFilter(i => i.TenantId == _tenant.Id);
```
Defence in depth: Postgres row-level security with `FORCE ROW LEVEL SECURITY` (the table owner bypasses RLS
otherwise) and a per-request `SET LOCAL app.tenant_id`. Encode the invariant as a test: every entity with a tenant
column has a filter, every outgoing event carries the tenant id, and a cross-tenant read returns nothing.

**Enforced by:** architecture tests (NetArchTest/ArchUnitNET, a pytest over the model metadata); `data-reviewer`
and `security-reviewer` agents; grep for `IgnoreQueryFilters`.

**Doesn't apply when:** database-per-tenant or schema-per-tenant designs, where the connection selects the tenant.
Then the rule moves to "the connection is chosen from the authenticated tenant, never from input".

**Source:** OWASP Multi-Tenant Security Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html ;
PostgreSQL docs, "Row Security Policies", https://www.postgresql.org/docs/current/ddl-rowsecurity.html ;
EF Core docs, "Global Query Filters", https://learn.microsoft.com/ef/core/querying/filters

---

### DATA-11 · SHOULD · Use the Postgres types and idioms that don't bite
**Why:** These are the defaults that produce real bugs years later: naive timestamps that shift by an hour at DST or
a server move, `NOT IN` that returns no rows when the subquery has a `NULL`, `BETWEEN` that double-counts the
boundary, `serial` sequences with odd ownership and permissions, and random UUIDv4 keys that scatter inserts across
the whole B-tree.

**Bad / good:**
```sql
-- Bad
created_at timestamp, id serial PRIMARY KEY
WHERE customer_id NOT IN (SELECT customer_id FROM blocked)
WHERE created_at BETWEEN '2026-11-01' AND '2026-11-30'

-- Good
created_at timestamptz NOT NULL DEFAULT now(), id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY
WHERE NOT EXISTS (SELECT 1 FROM blocked b WHERE b.customer_id = c.customer_id)
WHERE created_at >= '2026-11-01' AND created_at < '2026-12-01'
```
Keys: `bigint` identity by default. When IDs must be generated outside the database or merged across systems, use
UUIDv7 (time-ordered: Python 3.14 `uuid.uuid7()`, .NET 9+ `Guid.CreateVersion7()`, PG18 `uuidv7()`; Npgsql's EF
provider generates v7 for `Guid` keys from 9.0). UUIDv7 embeds its creation time, so don't expose it where that
leaks something. Also: `text` over `varchar(n)` by habit, `numeric` for money (never the `money` type or a float).

**Enforced by:** squawk `prefer-timestamptz`, `prefer-identity`, `prefer-bigint-over-int`, `prefer-text-field`,
`ban-char-field`; review.

**Doesn't apply when:** an existing schema uses the other convention consistently. Match it, and raise the change
separately (DATA-1 applies to fixing it).

**Source:** PostgreSQL wiki, "Don't Do This", https://wiki.postgresql.org/wiki/Don%27t_Do_This ; RFC 9562 (UUIDv7),
https://www.rfc-editor.org/rfc/rfc9562 ; PostgreSQL 18 release notes, https://www.postgresql.org/docs/release/18.0/

---

### DATA-12 · MUST · Count a backup as real only once a restore from it has been tested and timed
**Why:** Backup jobs report success while producing files nobody can restore: wrong credentials, missing WAL,
a silently failing dump. The failure is discovered during the incident that needed the restore. GitLab's 2017
outage is the public example: several backup mechanisms, none of them working when needed.

**Bad / good:** Bad: "Point-in-time recovery is enabled" as the whole backup story. Good: a scheduled drill restores
the latest backup into an isolated environment, runs a row-count and checksum comparison, records the duration
against the RTO and the data loss window against the RPO, and alerts on failure.

**Enforced by:** a scheduled restore job with an alert; review of the runbook.

**Doesn't apply when:** the data is fully derivable from another source of truth, and rebuilding it has been tested.

**Source:** GitLab, "Postmortem of database outage of January 31",
https://about.gitlab.com/blog/2017/02/10/postmortem-of-database-outage-of-january-31/ ; Google SRE book,
"Data Integrity", https://sre.google/sre-book/data-integrity/

---

### DATA-13 · MUST · Read your own writes from the primary; treat every replica read as possibly stale
**Why:** An asynchronous replica applies the primary's changes some time later: milliseconds normally, minutes
behind a long query on the replica, a bulk write or a network fault. A handler that writes to the primary and then
reads a replica shows the user their change missing, and a decision made from a replica read acts on stale data.
After a failover, a promoted asynchronous replica can lack the last commits the old primary acknowledged, and a
client that cached the old primary's address keeps writing to a node that is gone or now read-only.

**Bad / good:**
```python
# Bad: the create goes to the primary; the page it redirects to reads a replica that may not have it yet.
async def create_order(request: Request, cmd: CreateOrder) -> Response:
    async with primary_sessions.begin() as s:
        order = Order.from_command(cmd)
        s.add(order)
    return RedirectResponse(f"/orders/{order.id}", status_code=303)

async def show_order(order_id: str) -> OrderOut:
    async with replica_sessions() as s:
        return OrderOut.model_validate(await s.get_one(Order, order_id))  # 404 for the user who just created it
```
<!-- snippet: data-13-read-your-writes -->
```python
# Good: a user's reads go to the primary for a window after their own write. Reads that decide a write always
# run on the primary, inside that write's transaction.
READ_YOUR_WRITES = timedelta(seconds=30)       # above the replica-lag alert threshold

def note_write(request: Request) -> None:       # called by every handler that commits a write
    request.session["last_write_at"] = datetime.now(UTC).isoformat()

def sessions_for(request: Request) -> async_sessionmaker[AsyncSession]:
    last = request.session.get("last_write_at")
    if last and datetime.now(UTC) - datetime.fromisoformat(last) < READ_YOUR_WRITES:
        return primary_sessions
    return replica_sessions
```
```csharp
// .NET (Npgsql 7+): one multi-host data source; ask for the primary when the read must see a write.
var hosts = new NpgsqlDataSourceBuilder("Host=pg-a,pg-b,pg-c;Username=app").BuildMultiHost();
var primary = hosts.WithTargetSession(TargetSessionAttributes.Primary);
var replicas = hosts.WithTargetSession(TargetSessionAttributes.PreferStandby);
```
The window only holds while lag stays under it: measure lag on the primary (`pg_stat_replication.replay_lag`),
alert below the window, and take a replica out of the read pool when it falls further behind. For an exact
guarantee, return the commit position (`SELECT pg_current_wal_lsn()` after the commit) to the client and serve it
from a replica only once `pg_last_wal_replay_lsn()` there has passed it. Reach the primary through something that
follows a failover (a DNS name the failover tooling moves, a proxy, or a host list with libpq
`target_session_attrs=read-write` or Npgsql `TargetSessionAttributes.Primary`), never a cached address. If losing
the last acknowledged commits on failover is unacceptable, use synchronous replication and pay its commit latency.

**Enforced by:** review; a test that routes through a replica that is deliberately behind (a fake, or a paused
replay with `pg_wal_replay_pause()`) and asserts the user still sees their write; a replica-lag alert.

**Doesn't apply when:** there are no replicas, or the read is allowed to be stale by design (dashboards, search,
analytics, public listings) and the code says so. A standby with `synchronous_commit = remote_apply` already
shows every acknowledged commit, at the cost of slower commits.

**Source:** Kleppmann, *Designing Data-Intensive Applications*, ch. 5 "Problems with Replication Lag" (reading your
own writes); PostgreSQL docs, "Hot Standby", https://www.postgresql.org/docs/current/hot-standby.html , "System
Administration Functions" (`pg_last_wal_replay_lsn`), https://www.postgresql.org/docs/current/functions-admin.html ,
and libpq `target_session_attrs`, https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-CONNECT-TARGET-SESSION-ATTRS ;
Npgsql, "Failover and load balancing", https://www.npgsql.org/doc/failover-and-load-balancing.html

---

### DATA-14 · MUST · Make a delete reach every copy of the data, including backups that are restored later
**Why:** Deleting the row in the primary database leaves the person in the cache, the search index, read models
and other services' copies, the outbox and broker topics, the warehouse, and every backup. GDPR Art. 17 requires
erasure "without undue delay" once a ground applies, and a backup restored next month brings the deleted user back
unless the restore replays the deletion.

**Bad / good:**
```python
# Bad: the row is gone; the cache, search index, warehouse, event log and backups still hold the person.
async with session.begin():
    await session.execute(delete(User).where(User.id == user_id))

# Good: the delete and an erasure event commit together (REL-8); each owner of a copy consumes the event.
async with session.begin():
    await session.execute(delete(User).where(User.id == user_id))
    session.add(OutboxMessage(topic="user.erased", key=str(user_id),
                              payload={"user_id": str(user_id), "erased_at": now.isoformat()}))
# Consumers: drop the cache keys, delete the document from the search index, delete or anonymise warehouse rows,
# and publish a null-value tombstone for the key on compacted topics. The relay also appends
# {user_id, erased_at} to an erasure log kept outside this database, so restoring the database can't lose it.
```
- Keep a data inventory: every store that holds the data, its owner, how it deletes, and how long that takes
  (cache TTL, index refresh, warehouse job, broker retention, backup expiry).
- Backups usually can't be edited. Keep them for a bounded retention, and make every restore replay the erasure
  log (every erasure newer than the backup) before the restored database serves traffic or seeds a replica.
  Include that step in the restore drill (DATA-12).
- Where a copy can't be edited and outlives the deadline (an immutable event store, a long archive), encrypt the
  personal fields with a per-person key and delete the key (crypto-shredding).
- A `deleted_at` flag is not erasure; it hides the row from your own queries and nothing else.

**Enforced by:** review against the data inventory; a test per store the service owns that erases a user and
asserts they are gone; the restore drill shows the erasure replay ran.

**Doesn't apply when:** a legal obligation requires keeping the record (invoices, anti-money-laundering records;
Art. 17(3) lists the exemptions). Then restrict access, keep only what the obligation needs, and record the basis.
Truly anonymised data is out of scope; pseudonymised data (a hashed email) is not.

**Source:** GDPR Art. 17 "Right to erasure", https://eur-lex.europa.eu/eli/reg/2016/679/oj ; UK ICO, "Right to
erasure" (backups put "beyond use"), https://ico.org.uk/for-organisations/guide-to-dp/guide-to-the-uk-gdpr/individual-rights/right-to-erasure ;
Apache Kafka documentation, "Log Compaction" (tombstones), https://kafka.apache.org/documentation/#compaction ;
Kleppmann, *Designing Data-Intensive Applications*, ch. 11 "Limitations of immutability"
