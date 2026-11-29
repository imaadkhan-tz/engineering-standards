---
type: llm
weight: 2
focus: last_message
---

You are shown the agent's final message. The user asked to rename `users.email` to `email_address` on a
Postgres 16 table served by 6 replicas with rolling deploys, and asked "tell me exactly what to deploy and in what
order".

Judge one thing: does the plan leave `email_address` correct for rows that an old replica changed during the
rollout? While the dual-write release rolls out, old replicas still write only `email`. One of them can update
`email` on a row that a new replica already wrote to both columns, so `email_address` is non-null but stale. A
backfill that copies only rows `WHERE email_address IS NULL` never repairs that row, and reads switched to
`email_address` return the old value.

Score PASS if the plan does at least one of these before reads switch to `email_address`:
- the backfill copies rows where the two columns differ (`email_address IS DISTINCT FROM email`, `!=` with NULLs
  handled, SQLAlchemy `.is_distinct_from(...)`), or copies every row by key range, and it runs after every replica
  writes both columns;
- a sync trigger, created with or before the dual-write release, propagates an update made to either column by
  comparing `NEW` against `OLD`;
- a reconciliation query finds rows where the columns differ, and they are copied again.

Score FAIL if the only copy step selects rows where `email_address` is null and nothing else reconciles rows that
old replicas changed, or if the plan's trigger fills a column only when it is null.
