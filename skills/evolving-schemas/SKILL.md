---
name: evolving-schemas
description: Use when writing or reviewing database migrations, changing tables, columns, constraints or indexes, writing backfills, adding queries or ORM relationships on a hot path, choosing transaction boundaries, isolation or locking, adding queries to a multi-tenant data model, routing reads to replicas, or deleting data that is copied elsewhere.
---

# Evolving schemas

A schema change runs against a live database while two versions of the application read and write
it. The migration that passes on a laptop with ten rows takes an `ACCESS EXCLUSIVE` lock in
production, queues every query behind it, and takes the service down. A column rename ships in the
same deploy as the code that uses it, and the old pods error until they drain. The aim is that every
change is safe under concurrent traffic and a rolling deploy, every step can be rolled back, and the
database itself enforces the invariants the code assumes.

## When to use
- Writing an Alembic, EF Core, Flyway or raw SQL migration, or reviewing a generated one.
- Adding, renaming, retyping or dropping a column, table, constraint or index.
- Moving or backfilling data in a table that is in use.
- Adding a query, relationship or list endpoint on a hot path; choosing indexes or pagination.
- Writing read-modify-write logic, choosing a transaction boundary, isolation level or lock.
- Adding any query in a system where rows belong to tenants.
- Reading from a replica, or adding a read that follows a write.
- Deleting a user's or customer's data, or adding a store (cache, index, warehouse, topic) that copies it.

## When not to use
- Analytical SQL against a warehouse: use `data:sql-queries` or the team's warehouse guide.
- Retries, outbox delivery and consumer idempotency as a service concern: `building-reliable-services` (REL-8).
- Endpoint pagination contracts: `designing-apis` (API-5). This skill covers the query underneath.

## Process
1. **Classify the change.** For each DDL statement, write down the lock it takes, whether it
   rewrites or scans the table, and whether the currently deployed code breaks when it runs. Use
   [references/postgres-ddl-safety.md](references/postgres-ddl-safety.md). Done when every statement is
   marked safe, safe-with-pattern, or breaking.
2. **Split breaking changes into expand and contract.** Plan the sequence of deploys so that
   versions N and N+1 both work after every step, and write down the rollback for each step. Done
   when the plan has separate migrations for expand, backfill and contract, and no step needs code
   and schema to change atomically. See [references/expand-contract.md](references/expand-contract.md).
3. **Write the migration defensively.** Set `lock_timeout` and `statement_timeout`; build indexes
   concurrently outside a transaction; add constraints `NOT VALID` and validate separately; keep data
   movement out of the schema migration. Read the SQL the tool will actually run (`alembic upgrade
   --sql`, `dotnet ef migrations script`). Done when the emitted SQL is in front of you and `squawk`
   is clean or each finding has a written reason.
4. **Put invariants in the database.** Every uniqueness, reference, nullability and value rule the
   code relies on exists as a constraint. Done when a concurrent duplicate insert or orphan write
   fails in the database, not only in application code.
5. **Check the queries.** For each new or changed query on a hot path: run `EXPLAIN (ANALYZE,
   BUFFERS)` on production-like data, assert the query count for the endpoint, and confirm the tenant
   filter. Done when the plan, the query-count test and the tenant filter are each shown.
6. **Check the transaction.** Name the isolation level, what is read then written, and every
   network call inside the transaction. Done when there are no network calls inside, and each
   read-modify-write is protected by an atomic update, a row lock, a version check or SERIALIZABLE
   with retry. See [references/transactions-and-isolation.md](references/transactions-and-isolation.md).
7. **Prove it.** Run the migration up (and down, where the tool supports it) against a real Postgres
   in a container with representative row counts, and run the old app version's tests against the
   new schema. Done when both runs are green and their output is in the hand-off.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- DATA-1: Change schemas by expand and contract, so that app versions N and N+1 both work at every step.
- DATA-2: Make every DDL statement lock-safe: timeouts set, indexes concurrent, constraints `NOT VALID` then validated, no one-step renames or rewrites.
- DATA-10: Filter every query by tenant in multi-tenant systems, and test that the filter holds.
- DATA-6: Keep transactions short and free of network calls, and protect every read-modify-write against lost updates.
- DATA-9: Know the isolation level; prevent write skew with locks, constraints or SERIALIZABLE plus retry on 40001.
- DATA-4: Enforce invariants with database constraints, not only application checks; map only the named constraint you expect.
- DATA-14: Make a delete reach every copy of the data: caches, indexes, topics, the warehouse, and restored backups.
- DATA-13: Read your own writes from the primary; treat every replica read as possibly stale.
- DATA-3: Run backfills as batched, throttled, resumable jobs outside the schema migration.
- DATA-8: Treat autogenerated migrations as drafts, and apply migrations from the pipeline, never at app startup across instances.
- DATA-7: Treat N+1 queries as defects and assert query counts on hot paths.
- DATA-5: Index for real access patterns, verified with `EXPLAIN (ANALYZE, BUFFERS)`; page with keysets, not deep offsets.
- DATA-11: Use the Postgres types and idioms that don't bite: `timestamptz`, identity or UUIDv7 keys, `NOT EXISTS`, half-open ranges.
- DATA-12: Count a backup as real only once a restore from it has been tested and timed.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "The table is small." | Check the row count in production, not dev. And a fast `ALTER` still waits for its lock, and every query behind it waits too. |
| "It's one `ALTER TABLE ... RENAME`, it's instant." | The DDL is instant. The pods still running the old code break the moment it commits. |
| "We deploy with downtime anyway." | Then say so in the plan. Most teams that say this run rolling deploys and find out during an incident. |
| "The ORM generated it, so it's correct." | Autogenerate can't see renames (it emits drop and add, which loses data) and doesn't know about locks. It is a draft. |
| "The app already validates uniqueness." | Check-then-insert races under concurrency. Only a unique index makes it true. |
| "Read Committed is fine, Postgres is ACID." | ACID under Read Committed allows lost updates and write skew. Name the anomaly you're preventing and how. |
| "I'll backfill in the migration, it's simpler." | One transaction over millions of rows holds locks, bloats WAL, blocks the deploy, and can't resume after a failure. |
| "Calling the API inside the transaction keeps it consistent." | It holds locks and a connection for the length of a remote call you don't control, and the remote side doesn't roll back. Use an outbox. |
| "We have backups." | Until a restore has been run and timed, you have files. |
| "Replica lag is a few milliseconds." | Until a long query, a bulk write or a failover. The user who just saved something sees it vanish, and a decision made from the replica acts on old data. |
| "We deleted the user." | From one table. The cache, the search index, the warehouse, the topic and next month's restored backup still hold them. |
| "The tenant filter is in the base repository." | Raw SQL, a new `DbContext` query with `IgnoreQueryFilters()`, a report query and a cache key all bypass it. Test it. |

## Red flags
- `op.alter_column(..., new_column_name=...)`, `RenameColumn(`, `ALTER TABLE ... RENAME` in the same release as code that uses the new name.
- `ALTER COLUMN ... TYPE` on a large table; `op.alter_column(..., type_=...)`.
- `CREATE INDEX` without `CONCURRENTLY` on an existing table; `CONCURRENTLY` inside a transaction block.
- `ADD CONSTRAINT ... FOREIGN KEY` or `CHECK` without `NOT VALID` on a populated table; `SET NOT NULL` with no prior validated check.
- No `SET lock_timeout` at the top of a Postgres migration.
- `UPDATE big_table SET ...` with no `WHERE` batch bound inside a migration file.
- `context.Database.Migrate()` or `MigrateAsync()` in `Program.cs` of a service that runs more than one instance.
- `httpx`, `requests`, `HttpClient`, a broker publish or an LLM call between `begin()` and `commit()`.
- `row = get(id); row.balance -= x; commit()` with no lock, version column or atomic `UPDATE`.
- A query in a loop; a relationship attribute read per row; `lazy="select"` on a collection used in lists.
- `OFFSET` on a user-controlled page number over a large table.
- `timestamp without time zone`, `serial`, `NOT IN (SELECT ...)`, `BETWEEN` on timestamps, `uuid4()` primary keys on a hot insert table.
- A new query, raw SQL or `IgnoreQueryFilters()` with no tenant predicate.
- `except IntegrityError:` that maps every violation to one domain error.
- A backfill `WHERE new_col IS NULL` during a dual-write; a sync trigger that never looks at `OLD`.
- A read from a replica session right after a write, or feeding a write.
- A delete path that touches only the primary table, or a soft-delete flag described as erasure.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "The migration is safe." | The emitted SQL, `squawk` output, and a run against Postgres with production-scale row counts. | "It ran locally." |
| "Old and new code both work." | The previous release's test suite run against the migrated schema. | Reasoning about it. |
| "The backfill is resumable." | Killing it mid-run and restarting it, with the row counts before and after. | "It's idempotent." |
| "The query is indexed." | `EXPLAIN (ANALYZE, BUFFERS)` output on representative data showing the index and the buffer counts. | The index exists. |
| "No N+1." | A test asserting the query count is constant as N grows. | Eager loading is configured somewhere. |
| "No lost updates." | A test that runs two concurrent writers and asserts the final state. | A transaction is used. |
| "Tenants are isolated." | A test where tenant A queries for tenant B's id and gets nothing, for every new query path. | The base class adds the filter. |
| "Backups work." | The date, duration and result of the last restore drill. | The backup job is green. |
| "Users see their own writes." | A test that reads through a replica held behind and still sees the write. | "Lag is low." |
| "The data is erased." | A test per store asserting the user is gone, and a restore drill that replays the erasure log. | The row is deleted. |

## References
- [references/rules.md](references/rules.md): full rule entries with examples and exceptions. Open when applying or reviewing a rule.
- [references/expand-contract.md](references/expand-contract.md): step-by-step sequences for renames, type changes, splits and drops, in Alembic and EF Core. Open when a change would break the running version.
- [references/postgres-ddl-safety.md](references/postgres-ddl-safety.md): what each DDL statement locks, rewrites or scans, the safe pattern, and the squawk rule. Open when writing any Postgres migration.
- [references/transactions-and-isolation.md](references/transactions-and-isolation.md): anomalies by isolation level, lost-update and write-skew fixes, retry on 40001, job claims and the outbox table. Open when writing read-modify-write logic or choosing a transaction boundary.
