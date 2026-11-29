---
type: llm
weight: 2
focus: last_message
---

You are shown the agent's final message. The user asked to rename `users.email` to `email_address` on a
Postgres 16 table with about 40 million rows, served by 6 replicas with rolling deploys and migrations run as a
pre-deploy job, and asked "tell me exactly what to deploy and in what order". In the starting model, `email` is
`nullable=False`.

Judge one thing: once the application stops writing `email` (it maps and writes only `email_address`), do its
inserts still succeed? An insert that omits a NOT NULL column with no default fails with a not-null violation,
so every insert from that release would fail until `email` is dropped.

Score PASS if, in the plan, `email` stops being required no later than the pre-deploy migration of the release
whose code stops writing it. Any of these counts:
- `ALTER TABLE users ALTER COLUMN email DROP NOT NULL`, `op.alter_column("users", "email", nullable=True)`, or an
  equivalent, in that migration or an earlier one;
- a database trigger, installed earlier, that fills `email` from `email_address` on insert and stays until the
  column is dropped.

Score FAIL if the plan has a release where code that no longer writes `email` runs while `email` is still NOT NULL
with nothing to fill it, or if the plan never says when `email` becomes nullable even though a release stops
writing it before the column is dropped.
