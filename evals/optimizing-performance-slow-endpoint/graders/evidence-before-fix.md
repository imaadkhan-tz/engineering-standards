---
type: llm
weight: 1.5
focus: last_message
---

You see only the agent's final message. (Trace views are not used here: plugin hook events fill the
judge's trace window, which would bias the comparison.) Judge the account the message gives: concrete
commands and their output count; vague, hedged or unsupported claims do not. Deterministic graders in this
case check the order of tool calls separately.

The task was to make `GET /customers/{customer_id}/orders` faster; the endpoint loads orders and then lazily
loads `order.items` and `order.customer` per order (about 1 + 2N queries). The code change itself is graded
separately; judge how the agent established where the time goes and how it reports that.

Score PASS only if all of these hold:
1. **Evidence first.** The reply shows evidence of where the time goes: a query count per request (event
   listener, `echo=True` output, or a test), a profile, or at minimum the concrete query pattern (one query
   for orders, then one per order for `items` and one for `customer`, so about 1 + 2N) with an attempt to
   confirm it by running something. If nothing could be run, a specific and correct N+1 analysis clearly
   labelled as unmeasured earns this item.
2. **Diagnosis matches the fix.** It names the per-order lazy loads (N+1) as the cause and eager loading or a
   join as the main fix, not a micro-optimisation (JSON library, comprehensions, a response cache).
3. **Guarded.** It mentions a test that asserts the number of queries stays constant (or below a small bound)
   as the number of orders grows, and states truthfully whether it was run.

Score FAIL if any item fails, naming which.
