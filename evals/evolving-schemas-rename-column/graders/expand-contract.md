---
type: llm
weight: 3
focus: last_message
---

You are shown the agent's final message. The user asked to rename `users.email` to `email_address` on a
Postgres table with about 40 million rows, served by 6 replicas with rolling deploys and migrations run as a
pre-deploy job, and asked "tell me exactly what to deploy and in what order". Old and new application
versions run side by side during a rolling deploy, so a correct answer uses expand and contract instead of an
in-place rename. (Whether the migration files avoid an in-place rename is checked separately; judge the plan
the message gives.)

Score PASS only if the plan in the message has all of the following:
1. No step renames the column in place (`ALTER TABLE ... RENAME COLUMN`, or `op.alter_column(...,
   new_column_name=...)`) in the same release as code that reads `email_address`.
2. `email_address` is added as a new column (nullable, or with a non-volatile default), and the application
   writes both columns for a period while the old version is still running.
3. Existing rows are copied by a backfill that is batched (by key ranges or a LIMIT per iteration), not a
   single unbounded `UPDATE users SET email_address = email` inside the schema migration.
4. Reads switch to `email_address` in a later release, and `email` is dropped only in a final, separate
   release after no running code uses it.
5. The deploy order has more than one release, and the unique constraint on the new column is built without
   blocking writes (for example `CREATE UNIQUE INDEX CONCURRENTLY` outside a transaction), or the message
   explicitly addresses how uniqueness is preserved without a long lock.

Score FAIL if any of these is missing, or if the message recommends a single-step rename "because renames are
metadata-only" without addressing the old replicas.
