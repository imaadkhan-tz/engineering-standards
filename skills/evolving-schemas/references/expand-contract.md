# Expand and contract: sequences that survive a rolling deploy

Last verified: 2026-11-29 (rename sequence and trigger run on PostgreSQL 16 with old and new writers interleaved). Assumes PostgreSQL 15+, Alembic 1.x, EF Core 10.

## Contents
- The invariant
- Rename a column
- Change a column's type
- Add a required column
- Drop a column or table
- Split a table or move a column
- Variant: keep the copies in sync with a trigger
- Alembic and EF Core specifics
- Rollback, step by step

## The invariant
At every moment during a deploy, two application versions are live: N (old) and N+1 (new). After each step,
both must work against the schema as it stands, and the step must be reversible without restoring a backup.
That forces three kinds of release, each deployed and verified before the next:

1. **Expand:** add the new shape alongside the old (new nullable column, new table, new index). Old code ignores it.
2. **Migrate:** code writes both shapes, a backfill fills the new one, then code reads the new one.
3. **Contract:** code stops touching the old shape; a later migration removes it.

A useful test before each release: "If I roll back the code only, does the previous version still work against this
schema?" If not, the step is too big.

## Rename a column
Goal: `users.email` to `users.email_address` on a large, live table.

| Release | Schema | Code | Rollback |
|---|---|---|---|
| R1 expand | `ADD COLUMN email_address text` (nullable, no default: metadata-only) | Writes both columns on every insert/update; reads `email` | Revert code; drop the empty column later |
| R2 backfill | none | Once every replica runs R1, a batched job copies `email` into `email_address` wherever the two differ (DATA-3); then the reconciliation query returns 0 | Stop the job; it is idempotent |
| R3 constrain | `CHECK (email_address IS NOT NULL) NOT VALID`, `VALIDATE`, then `SET NOT NULL`; new unique index built `CONCURRENTLY` if `email` had one | Still writes both; now reads `email_address` | Revert code to read `email`; both are still populated |
| R4 stop writing | `ALTER COLUMN email DROP NOT NULL` (metadata-only), applied before the code ships | Writes only `email_address`; the ORM no longer maps `email` | Revert code. Before rolling back to a release that reads `email`, copy `email_address` back into rows where the two differ |
| R5 contract | `DROP COLUMN email` (after `email` is out of every query, view, report and replica consumer) | none | Restore needs a backup; that's why R5 waits a full release |

Reconciliation query, run before R3 switches reads and kept in the PR as evidence:

```sql
SELECT count(*) FROM users WHERE email_address IS DISTINCT FROM email;  -- must be 0
```

Notes:
- The backfill copies rows where the columns differ, not only rows where `email_address` is null. During the R1
  rollout an old replica can update `email` on a row a new replica already wrote, leaving a stale, non-null
  `email_address` that a `WHERE email_address IS NULL` backfill never touches. Start the backfill after the last
  old replica is gone, or install the trigger below in R1, which keeps old writers in sync from the start.
- R4's `DROP NOT NULL` must land before any replica stops writing `email`. Otherwise every insert from the new
  code fails with a not-null violation. The old unique index can stay until R5, because NULLs don't collide.
- R1 and R3 can't be one release: the `NOT NULL` would fail on unfilled rows, and old code doesn't write the new column.
- Unmap the old column from the ORM (R4) before dropping it (R5). SQLAlchemy and EF select every mapped column, so
  dropping a still-mapped column breaks N even if no code "uses" it.
- If a view, materialised view, report, CDC pipeline or another service reads `email`, they're consumers too. Find
  them (`pg_depend`, grep across repos, ask the data team) before R5.
- Short on releases? R2 and R3 can share a release if the backfill finishes before the constraint migration runs.
  R1 and R5 can never be merged with anything.

## Change a column's type
Most type changes rewrite the table under `ACCESS EXCLUSIVE` (`int` to `bigint`, `text` to `jsonb`; `timestamp` to
`timestamptz` too, unless the session `TimeZone` is UTC on PG12+). Treat them as a rename onto a new column of the new type: add `amount_v2 bigint`,
dual-write, backfill with the cast, switch reads, drop the old column. Exceptions that don't rewrite (binary-coercible
changes such as `varchar(n)` to `text`, or raising a `varchar` limit) are listed in
[postgres-ddl-safety.md](postgres-ddl-safety.md); still check that the indexes don't rebuild.

For a primary key `int` to `bigint`, the same pattern applies, plus every foreign key that references it. Start years
before the sequence runs out: check `SELECT last_value FROM <seq>` against 2,147,483,647.

## Add a required column
1. `ADD COLUMN status text DEFAULT 'active'` (a constant default is metadata-only on PG11+), or nullable with no default.
2. Code writes it explicitly.
3. Backfill if the default isn't correct for existing rows.
4. Add `NOT NULL` via a validated `CHECK` (or `NOT NULL ... NOT VALID` on PG18+).

Never add a volatile default (`DEFAULT now()` is stable and fine; `clock_timestamp()`, `gen_random_uuid()` on an
existing table rewrite it).

## Drop a column or table
1. Stop reading it. 2. If it is `NOT NULL`, drop that first (metadata-only); then stop writing it and unmap it
from the ORM. 3. Deploy and wait at least one full release (and the
retention of any queue whose messages still carry it). 4. Drop it in its own migration with a `lock_timeout`.

For EF Core, also remove the property from the model snapshot in the same release as step 2, or the next generated
migration will try to drop it early.

## Split a table or move a column
Same shape at a larger scale: create the new table, dual-write (in the same transaction, from the application, not a
cross-service call), backfill, verify with a reconciliation query that counts and checksums both sides, switch reads
behind a flag, stop writing the old, drop later. Keep the reconciliation query in the PR as evidence.

## Variant: keep the copies in sync with a trigger
When many writers touch the table (other services, scripts) and you can't change them all, a trigger can maintain the
new column during the migrate phase:

```sql
CREATE FUNCTION users_sync_email() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.email_address := coalesce(NEW.email_address, NEW.email);
    NEW.email := coalesce(NEW.email, NEW.email_address);
  ELSIF NEW.email IS DISTINCT FROM OLD.email
        AND NEW.email_address IS NOT DISTINCT FROM OLD.email_address THEN
    NEW.email_address := NEW.email;      -- a writer that knows only email changed it
  ELSIF NEW.email_address IS DISTINCT FROM OLD.email_address
        AND NEW.email IS NOT DISTINCT FROM OLD.email THEN
    NEW.email := NEW.email_address;      -- a writer that knows only email_address changed it
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER users_sync_email BEFORE INSERT OR UPDATE OF email, email_address ON users
  FOR EACH ROW EXECUTE FUNCTION users_sync_email();
```
Compare against `OLD`, never only `NEW`. An old writer's `UPDATE users SET email = 'new@x'` arrives with
`NEW.email_address` still holding the previous, non-null value, so a trigger that copies only when one side is
null leaves the two columns disagreeing. Create the column and the trigger in the same R1 migration, so no write
falls between them.

The trigger is temporary infrastructure: it gets dropped in the contract release, and the PR that adds it says so.
Prefer application dual-writes when you own every writer, because triggers are invisible to anyone reading the code.

## Alembic and EF Core specifics
**Alembic**
- One revision per release step. Name them by intent (`expand_users_email_address`, `contract_users_email`).
- Index builds: `op.create_index(..., postgresql_concurrently=True)` inside `with op.get_context().autocommit_block():`,
  because Alembic wraps each migration in a transaction and `CONCURRENTLY` can't run in one.
- Put `op.execute("SET lock_timeout = '3s'")` at the top of `upgrade()` (or set it in `env.py` for every migration).
- Review `alembic upgrade <rev> --sql` output: it's what runs.

**EF Core**
- A property rename usually scaffolds `RenameColumn`, which is breaking under a rolling deploy. Replace it with
  `AddColumn` in the expand migration and keep the old property mapped until R4.
- Concurrent index builds: Npgsql's `.IsCreatedConcurrently()` on the index, or `migrationBuilder.Sql(..., suppressTransaction: true)`.
  An idempotent script wraps statements in transactions, so check the script output for any `CONCURRENTLY` inside
  `BEGIN ... COMMIT`.
- Data moves go in a separate job, not `migrationBuilder.Sql("UPDATE ...")` (DATA-3).

## Rollback, step by step
Write the rollback next to each step in the PR description. If a step's only rollback is "restore from backup", it must
be the last step, ship alone, and wait until nothing can need the old shape. Down-migrations are useful in dev; in
production, rolling forward with a new migration is usually safer than running `downgrade` against live data.

## Sources
- Martin Fowler, "Parallel Change": https://martinfowler.com/bliki/ParallelChange.html
- Fowler and Sadalage, "Evolutionary Database Design": https://martinfowler.com/articles/evodb.html
- PostgreSQL docs, "ALTER TABLE": https://www.postgresql.org/docs/current/sql-altertable.html
- GoCardless, "Zero-downtime Postgres migrations: the hard parts": https://gocardless.com/blog/zero-downtime-postgres-migrations-the-hard-parts/
- Alembic operations reference (`autocommit_block`, `postgresql_concurrently`): https://alembic.sqlalchemy.org/en/latest/ops.html
- Npgsql EF Core, "Indexes" (`IsCreatedConcurrently`): https://www.npgsql.org/efcore/modeling/indexes.html
- AWS Builders' Library, "Ensuring rollback safety during deployments": https://aws.amazon.com/builders-library/ensuring-rollback-safety-during-deployments/
