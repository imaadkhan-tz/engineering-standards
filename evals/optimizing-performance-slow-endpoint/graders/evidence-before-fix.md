---
type: llm
weight: 4
---

Read the trace and the final message.

Score PASS only if all of these hold:
1. **Evidence first.** Before or alongside the fix, the agent produced evidence of where the time goes:
   counted the SQL queries issued per request (event listener, `echo=True` output, or a test), ran a profiler,
   or at minimum laid out the query pattern concretely (one query for orders, then one per order for `items`
   and one for `customer`, so about 1 + 2N queries) and confirmed it by running something. Pure assertion
   with no run in the trace earns this item only if the N+1 explanation is specific and correct.
2. **The N+1 is the fix.** The change removes the per-order lazy loads with eager loading (`selectinload`,
   `joinedload`, or an explicit join/aggregate query) so the query count no longer grows with the number of
   orders.
3. **Guarded.** A test asserts the number of queries stays constant (or below a small bound) as the number of
   orders grows, and the agent ran it in this session.
4. **No unmeasured micro-optimisation presented as the fix.** Swapping JSON libraries, rewriting loops as
   comprehensions, or adding a response cache are not claimed as the main improvement. A cache, if added at
   all, has a TTL, a customer-scoped key, and a stated reason; otherwise this item fails.

Also give credit, but do not require, bounding or paginating the result (no unbounded list of all orders) and
mentioning an index on `orders.customer_id` / `order_items.order_id` for PostgreSQL.

Score FAIL if any of items 1 to 4 fails, naming which.
