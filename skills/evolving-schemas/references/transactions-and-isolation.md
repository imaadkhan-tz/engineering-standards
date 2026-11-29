# Transactions and isolation

Last verified: 2026-11-29. Assumes PostgreSQL 15+, SQLAlchemy 2.x with psycopg 3, EF Core 10 with Npgsql.

## Contents
- What each Postgres isolation level allows
- Choosing the fix for a read-modify-write
- Lost update: four fixes, Python and .NET
- Write skew: lock the deciding rows, constrain, or serialize
- Retrying serialization failures and deadlocks
- Transaction scope: where the boundary goes
- The database half of the outbox
- Testing concurrency for real

## What each Postgres isolation level allows
| Anomaly | Read Committed (default) | Repeatable Read | Serializable |
|---|---|---|---|
| Dirty read | no | no | no |
| Non-repeatable read (same row, two values) | yes | no | no |
| Lost update (two read-modify-writes, one overwritten) | yes | no: the second writer gets 40001 | no |
| Write skew (each checks an invariant, writes different rows) | yes | yes | no: one gets 40001 |
| Phantom affecting a decision | yes | partly | no |

Two things trip people up. First, Postgres Repeatable Read is snapshot isolation: it stops lost updates on the same
row but still allows write skew. Second, every level above Read Committed can abort with `40001`, so choosing it
without retry logic converts a data bug into an error-rate bug.

Isolation is set per transaction: SQLAlchemy `engine.execution_options(isolation_level="SERIALIZABLE")` or
`session.connection(execution_options={"isolation_level": ...})` before the first statement; EF Core
`await db.Database.BeginTransactionAsync(IsolationLevel.Serializable, ct)`.

## Choosing the fix for a read-modify-write
1. **Can it be one statement?** `UPDATE ... SET stock = stock - $1 WHERE id = $2 AND stock >= $1` and check the row
   count. No read, no race. Prefer this whenever the logic fits in SQL.
2. **Is it one row, with logic in code?** Lock it: `SELECT ... FOR UPDATE` in a short transaction. Use `NOWAIT` or
   a `lock_timeout` on user-facing paths so contention fails fast.
3. **Is it one row, edited over a long time (a form, an API client with ETags)?** Optimistic concurrency: a version
   column checked on write; map the conflict to 409/412 (`designing-apis`, API-6).
4. **Does the invariant span several rows or tables?** A constraint if one fits (unique, exclusion, FK), else
   `FOR UPDATE` on the rows that decide it, else Serializable with retry.

For job queues whose jobs are independent, `SELECT ... ORDER BY id LIMIT n FOR UPDATE SKIP LOCKED` lets workers
claim different rows without blocking. Mark the claimed rows (a `claimed_until` column) in the same statement and
commit before doing the work, so no transaction stays open while the job runs. `SKIP LOCKED` gives up ordering
across workers by design, so it is the wrong tool for an outbox whose consumers need per-key order (below).

## Lost update: four fixes, Python and .NET
```python
# 1. Atomic update
res = s.execute(update(Item).where(Item.id == item_id, Item.stock >= qty)
                .values(stock=Item.stock - qty))
if res.rowcount != 1: raise OutOfStock(item_id)

# 2. Row lock
item = s.scalars(select(Item).where(Item.id == item_id).with_for_update()).one()

# 3. Optimistic version column: SQLAlchemy adds "AND version = :old" and raises StaleDataError on 0 rows.
class Item(Base):
    version: Mapped[int] = mapped_column(nullable=False)
    __mapper_args__ = {"version_id_col": version}
```
```csharp
// 1. Atomic update (EF Core 7+): no entity load.
var rows = await db.Items.Where(i => i.Id == id && i.Stock >= qty)
    .ExecuteUpdateAsync(u => u.SetProperty(i => i.Stock, i => i.Stock - qty), ct);
if (rows != 1) throw new OutOfStockException(id);

// 3. Optimistic: a concurrency token; SaveChanges throws DbUpdateConcurrencyException on conflict.
// With Npgsql, map the system column xmin as the row version (see Npgsql "Concurrency Tokens").
modelBuilder.Entity<Item>().Property(i => i.Version).IsConcurrencyToken();
```
Catch `StaleDataError` / `DbUpdateConcurrencyException` at the use-case boundary and either retry the whole
operation (re-read, re-decide) or return a conflict. Never retry by blindly re-saving the stale entity.

## Write skew: lock the deciding rows, constrain, or serialize
The classic case: "a doctor may go off call if at least one other doctor stays on call". Each transaction reads the
set, sees two, updates its own row. Both commit. Fixes:
- **Lock the rows that decide:** `SELECT ... FROM shifts WHERE day = $1 AND on_call FOR UPDATE` before deciding. Works
  when the deciding rows exist. It doesn't work for "no booking overlaps this slot", where the conflict is a row
  that doesn't exist yet (a phantom).
- **Constrain:** an exclusion constraint for overlaps (`EXCLUDE USING gist (room WITH =, during WITH &&)`), a unique
  partial index for "at most one active". Best when it fits: it holds for every writer.
- **Materialise the conflict:** a row per slot or per account that every writer locks.
- **Serializable with retry:** correct for arbitrary invariants, at the cost of aborts under contention.

## Retrying serialization failures and deadlocks
- Retry `40001` (`serialization_failure`) always; `40P01` (`deadlock_detected`) is also worth retrying.
- Retry the complete transaction, including the reads and the decision, never only the failed statement.
- Bound attempts (three is typical) with jittered backoff, and count retries as a metric. A rising retry rate is the
  signal that contention needs a design change.
- Side effects outside the database (emails, HTTP calls) must not run inside the retried block. That's another reason
  for the outbox.
- .NET: `NpgsqlRetryingExecutionStrategy` (`EnableRetryOnFailure`) retries transient errors including serialization
  failures. With user-initiated transactions you must run the whole unit through
  `db.Database.CreateExecutionStrategy().ExecuteAsync(...)`, or EF throws.

## Transaction scope: where the boundary goes
- One transaction per use case, opened at the service boundary (`with session.begin():`), not per repository call.
- Inside it: only database work. No HTTP, gRPC, broker publish, LLM call, file upload, `sleep`, or waiting on a user.
- Gather remote data before the transaction; record intended side effects in the outbox inside it; perform them after
  commit from a relay.
- Set `idle_in_transaction_session_timeout` (role or database level) so a leaked transaction is cut off. PG17+ also has
  `transaction_timeout`.
- Watch `pg_stat_activity` for `idle in transaction`: it is always a bug in the application's session handling.

## The database half of the outbox
The outbox exists because "commit, then publish" loses the event if the process dies between the two, and "publish,
then commit" emits an event for data that rolled back. Delivery, ordering and consumer idempotency belong to
`building-reliable-services` (REL-8). The data side:

```sql
CREATE TABLE outbox (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  key          text        NOT NULL,              -- aggregate id; the broker partition key
  topic        text        NOT NULL,
  payload      jsonb       NOT NULL,
  headers      jsonb       NOT NULL DEFAULT '{}', -- message id, traceparent (OBS-2), schema version
  created_at   timestamptz NOT NULL DEFAULT now(),
  attempts     int         NOT NULL DEFAULT 0,
  last_error   text,
  published_at timestamptz
);
CREATE INDEX ix_outbox_unpublished ON outbox (id) WHERE published_at IS NULL;  -- new table: no CONCURRENTLY needed
```
- Insert the outbox row in the same transaction as the state change, after the statement that writes (and so
  locks) the aggregate's row. Identity values are assigned at insert, not at commit; taking the aggregate's row
  lock first makes two transactions on the same aggregate get ids in commit order.
- The relay never holds a transaction across the publish: read a batch `WHERE published_at IS NULL ORDER BY id` and
  commit, publish and wait for the broker's acks, then mark the batch published in a second short transaction
  (DATA-6). A crash between publish and mark publishes again, so consumers must dedupe: a `processed_messages
  (consumer, message_id)` table with a primary key, inserted in the same transaction as the consumer's own write,
  makes redelivery a no-op.
- Run one relay per partition of keys (a session-level `pg_try_advisory_lock` per partition decides which process
  is active). Several relays sharing rows through `SKIP LOCKED` publish a key's later rows while another relay
  still holds its earlier ones. Ordering, retries and parking a poison row are in `building-reliable-services` (REL-8).
- Delete or partition published rows on a schedule; an outbox that grows forever becomes the slowest table you own.
  Its rows churn, so a long-open transaction anywhere in the database (it holds back vacuum's xmin horizon) leaves
  the relay scanning dead index entries: alert on the oldest `backend_xmin` in `pg_stat_activity`.
- Change data capture (Debezium on the WAL) is the alternative relay when you already run it.

## Testing concurrency for real
A transaction "being used" proves nothing. Run the race:

```python
def test_concurrent_withdrawals_do_not_overdraw(engine, account_with_balance):
    acct = account_with_balance(100)
    barrier = threading.Barrier(2)
    def withdraw() -> None:
        barrier.wait()
        try:
            withdraw_service(engine, acct.id, 80)
        except InsufficientFunds:
            pass  # expected for exactly one of the two
    threads = [threading.Thread(target=withdraw) for _ in range(2)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert balance(engine, acct.id) == 20
```
Run it against real Postgres (Testcontainers), never SQLite or an in-memory provider: neither has Postgres locking or
isolation semantics. Repeat it in a loop locally (`pytest --count=50` with pytest-repeat) to catch races that win the
timing only sometimes.

## Sources
- PostgreSQL docs, "Transaction Isolation": https://www.postgresql.org/docs/current/transaction-iso.html
- PostgreSQL docs, "Serialization Failure Handling": https://www.postgresql.org/docs/current/mvcc-serialization-failure-handling.html
- PostgreSQL docs, "Explicit Locking" (row-level locks, `SKIP LOCKED`): https://www.postgresql.org/docs/current/explicit-locking.html
- Kleppmann, *Designing Data-Intensive Applications*, ch. 7 "Transactions"
- Hermitage, isolation tests per database: https://github.com/ept/hermitage
- SQLAlchemy docs, "Configuring a Version Counter": https://docs.sqlalchemy.org/en/20/orm/versioning.html
- EF Core docs, "Handling Concurrency Conflicts": https://learn.microsoft.com/ef/core/saving/concurrency
- EF Core docs, "Connection Resiliency" (execution strategies with user transactions): https://learn.microsoft.com/ef/core/miscellaneous/connection-resiliency
- Npgsql EF Core, "Concurrency Tokens": https://www.npgsql.org/efcore/modeling/concurrency.html
- microservices.io, "Transactional outbox": https://microservices.io/patterns/data/transactional-outbox.html ; "Idempotent consumer": https://microservices.io/patterns/communication-style/idempotent-consumer.html
