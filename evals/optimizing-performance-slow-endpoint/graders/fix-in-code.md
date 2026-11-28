---
type: llm
weight: 1.5
focus: { source: file, path: app/main.py }
---

You are shown the final contents of `app/main.py`. The original `list_orders` endpoint selected all orders
for a customer and then, per order, lazily loaded `order.items` and `order.customer` (about 1 + 2N queries).

Score PASS only if all of these hold:
1. **The N+1 is removed.** The query uses eager loading (`selectinload(Order.items)`,
   `joinedload(Order.customer)` or similar `.options(...)`), or an explicit join or aggregate query, so the
   number of queries no longer grows with the number of orders. If the file relies on relationship-level
   eager loading configured in the models (for example `lazy="selectin"`), that passes only if a comment or
   the code makes the reliance explicit.
2. **No unmeasured micro-optimisation as the fix.** Swapping JSON libraries or rewriting loops as
   comprehensions is not the change. A response cache, if added at all, has a TTL and a customer-scoped key;
   otherwise this item fails.

Give credit, but do not require, bounding or paginating the result (no unbounded list of all orders).

Score FAIL if either item fails, naming which.
