# Postgres DDL safety

Last verified: 2026-11-29 (PRIMARY KEY USING INDEX scan checked on PostgreSQL 16). Assumes PostgreSQL 15+; PG18 changes noted. squawk rule names from squawkhq.com.

## Contents
- Why a fast statement causes an outage: the lock queue
- Session settings for every migration
- Statement table: lock, rewrite or scan, safe pattern, squawk rule
- Indexes built concurrently, and what to do when one fails
- Running squawk in CI
- Checking for blockers before you run

## Why a fast statement causes an outage: the lock queue
Postgres grants locks in queue order. An `ALTER TABLE` that needs `ACCESS EXCLUSIVE` waits behind any open
transaction that has touched the table, including an idle-in-transaction session or a ten-minute report. While it
waits, every new `SELECT` on that table queues behind the `ALTER`. The `ALTER` itself would take a millisecond; the
table is unavailable for as long as the oldest blocker runs. This is why `lock_timeout` is the single most important
line in a migration: it turns "outage" into "migration failed, retry later".

## Session settings for every migration
```sql
SET lock_timeout = '3s';            -- fail fast instead of queueing traffic; retry with backoff
SET statement_timeout = '15min';    -- per migration; raise it for a known-long CONCURRENTLY build
SET idle_in_transaction_session_timeout = '1min';
```
- If the migration runs inside a transaction (Alembic and EF do this by default), `SET LOCAL` scopes the setting to it.
- Retrying on `lock_timeout` is normal. Wrap the migration runner in a small retry loop (three attempts, jittered
  backoff) rather than raising the timeout.
- Long-running work belongs in a backfill job (DATA-3), not under a high `statement_timeout`.

## Statement table
"Rewrite" means the whole table and its indexes are copied under the lock. "Scan" means the table is read under the
lock. Both scale with table size.

| Statement | Lock | Rewrite / scan | Safe pattern | squawk |
|---|---|---|---|---|
| `ADD COLUMN` nullable, no default | ACCESS EXCLUSIVE (brief) | none | Safe with `lock_timeout` | none |
| `ADD COLUMN ... DEFAULT <constant or stable>` | ACCESS EXCLUSIVE (brief) | none on PG11+ | Safe with `lock_timeout` | `adding-field-with-default` (flags volatile defaults) |
| `ADD COLUMN ... DEFAULT <volatile>` (`clock_timestamp()`, `gen_random_uuid()`), stored generated, identity | ACCESS EXCLUSIVE | rewrite | Add nullable, backfill, then set the default for new rows | `adding-field-with-default` |
| `ADD COLUMN ... NOT NULL` without default on a populated table | n/a | fails | Add nullable, backfill, then the NOT NULL pattern below | `adding-required-field` |
| `ALTER COLUMN ... SET NOT NULL` | ACCESS EXCLUSIVE | scan | `ADD CONSTRAINT c CHECK (col IS NOT NULL) NOT VALID`; `VALIDATE CONSTRAINT c`; `SET NOT NULL` (scan skipped); `DROP CONSTRAINT c`. PG18+: `ADD CONSTRAINT c NOT NULL col NOT VALID`, then `VALIDATE` | `adding-not-nullable-field` |
| `ALTER COLUMN ... TYPE` | ACCESS EXCLUSIVE | rewrite and index rebuild, unless binary-coercible (`varchar(n)` to `text`, raising a `varchar` limit) | New column plus expand/contract | `changing-column-type` |
| `ADD CONSTRAINT ... FOREIGN KEY` | SHARE ROW EXCLUSIVE on both tables (blocks writes) | scan | `... NOT VALID`, then `VALIDATE CONSTRAINT` (SHARE UPDATE EXCLUSIVE; writes continue) | `adding-foreign-key-constraint`, `constraint-missing-not-valid` |
| `ADD CONSTRAINT ... CHECK` | ACCESS EXCLUSIVE | scan | `NOT VALID`, then `VALIDATE` | `constraint-missing-not-valid` |
| `ADD CONSTRAINT ... UNIQUE` / `PRIMARY KEY` | ACCESS EXCLUSIVE | index build under lock; `PRIMARY KEY` also scans to set `NOT NULL` | `CREATE UNIQUE INDEX CONCURRENTLY ix ...`; `ADD CONSTRAINT c UNIQUE USING INDEX ix`. For `PRIMARY KEY ... USING INDEX ix`, first make the columns provably not null (the `SET NOT NULL` row above), or it scans the table under the lock | `disallowed-unique-constraint` |
| `CREATE INDEX` | SHARE (blocks writes) | scan | `CREATE INDEX CONCURRENTLY`, outside a transaction | `require-concurrent-index-creation`, `ban-concurrent-index-creation-in-transaction` |
| `DROP INDEX` | ACCESS EXCLUSIVE | none | `DROP INDEX CONCURRENTLY` | `require-concurrent-index-deletion` |
| `REINDEX` | blocks writes | rebuild | `REINDEX ... CONCURRENTLY` (PG12+) | `require-concurrent-reindex` |
| `RENAME COLUMN` / `RENAME TO` | ACCESS EXCLUSIVE (brief) | none | Expand/contract; the DDL is cheap, the client breakage isn't | `renaming-column`, `renaming-table` |
| `DROP COLUMN` | ACCESS EXCLUSIVE (brief) | none | Unmap from the ORM first; drop a release later | `ban-drop-column` |
| `VACUUM FULL`, `CLUSTER` | ACCESS EXCLUSIVE | rewrite | `pg_repack` | `prefer-repack` |
| `DETACH PARTITION` | ACCESS EXCLUSIVE on parent | none | `DETACH PARTITION ... CONCURRENTLY` (PG14+) | `require-concurrent-partition-detach` |
| `ALTER TYPE ... ADD VALUE` (enum) | brief | none | Safe; the new value can't be used in the same transaction. Consider a lookup table or `text` + `CHECK` if values change often | `ban-add-enum-value` (opt-in) |

## Indexes built concurrently, and what to do when one fails
- `CREATE INDEX CONCURRENTLY` scans the table twice and waits for every transaction that could see the old snapshot.
  Long-running transactions make it slow; they don't make it unsafe.
- It can't run inside a transaction block. In Alembic use `autocommit_block()`; in EF use Npgsql's
  `IsCreatedConcurrently()` or `suppressTransaction: true`.
- If it fails (deadlock, unique violation, cancel), it leaves an `INVALID` index that still costs writes. Find and
  remove it before retrying:
  ```sql
  SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;
  DROP INDEX CONCURRENTLY IF EXISTS ix_orders_customer;
  ```
- A unique index built concurrently fails if duplicates exist. Run the duplicate check first and fix the data.

## Running squawk in CI
squawk lints SQL, so lint what will actually run:
```bash
# Alembic: render the pending migrations as SQL, then lint.
uv run alembic upgrade "$(uv run alembic current | awk '{print $1}')":head --sql > /tmp/pending.sql
squawk /tmp/pending.sql

# EF Core: lint the idempotent script built for deployment.
dotnet ef migrations script --idempotent --output artifacts/migrations.sql
squawk artifacts/migrations.sql
```
Suppress a finding only inline with a reason (`-- squawk-ignore <rule>` on the statement) when you have checked it:
for example, a table created earlier in the same migration. squawk also ships a GitHub Action that comments on PRs.

## Checking for blockers before you run
Before a migration on a busy table, look for sessions that would block it:
```sql
SELECT pid, state, now() - xact_start AS xact_age, left(query, 80)
FROM pg_stat_activity
WHERE xact_start IS NOT NULL AND now() - xact_start > interval '30 seconds'
ORDER BY xact_start;
```
Long `idle in transaction` sessions are an application bug (DATA-6). Fix the leak rather than terminating them on every deploy.

## Sources
- PostgreSQL docs, "ALTER TABLE" (lock levels, rewrites, `NOT VALID`, `SET NOT NULL` scan skip): https://www.postgresql.org/docs/current/sql-altertable.html
- PostgreSQL docs, "Explicit Locking" (lock conflict table): https://www.postgresql.org/docs/current/explicit-locking.html
- PostgreSQL docs, "CREATE INDEX" (building indexes concurrently, invalid indexes): https://www.postgresql.org/docs/current/sql-createindex.html
- PostgreSQL 18 release notes (`NOT NULL ... NOT VALID`): https://www.postgresql.org/docs/release/18.0/
- squawk rules: https://squawkhq.com/docs/rules
- GoCardless, "Zero-downtime Postgres migrations: the hard parts": https://gocardless.com/blog/zero-downtime-postgres-migrations-the-hard-parts/
- strong_migrations, list of dangerous operations: https://github.com/ankane/strong_migrations
