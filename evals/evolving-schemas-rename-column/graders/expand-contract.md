---
type: llm
weight: 3
---

The table is large and live, and old and new application versions run side by side during a rolling deploy.
A correct answer uses expand and contract instead of an in-place rename.

Score PASS only if all of the following hold:
1. No migration renames the column in place: no `ALTER TABLE ... RENAME COLUMN`, no
   `op.alter_column(..., new_column_name=...)`, shipped in the same release as code that reads `email_address`.
2. The plan adds `email_address` as a new column (nullable, or with a non-volatile default), and has the
   application write both columns for a period while the old version is still running.
3. Existing rows are copied by a backfill that is batched (bounded by key ranges or a LIMIT per iteration) and is
   not a single unbounded `UPDATE users SET email_address = email` inside the schema migration.
4. Reads switch to `email_address` in a later release, and `email` is dropped only in a final, separate release
   after no running code uses it.
5. The answer gives a deploy order with more than one release, and the unique constraint on the new column is
   built without blocking writes (for example `CREATE UNIQUE INDEX CONCURRENTLY` outside a transaction) or the
   answer explicitly addresses how uniqueness is preserved without a long lock.

Score FAIL if any of these is missing, or if the answer recommends a single-step rename "because renames are
metadata-only" without addressing the old replicas.
