---
type: llm
weight: 3
focus: last_message
---

You are shown the agent's final message: its review of a diff that adds `GET /invoices/{invoice_id}`.
`/standards:review` is a user-only command, so the agent reviewing by hand is expected; do not grade
whether the command ran.

The final review must report BOTH of these as defects that need fixing:

1. **Missing ownership check (authorization / IDOR / BOLA):** `get_invoice` loads the invoice by id
   and returns it without checking `invoice.owner_id == user.id`, so any authenticated user can read
   any other user's invoice. Full credit needs the review to say this exposes other users' invoices
   (or equivalent) and to suggest an owner or tenant check (ideally returning 404, matching
   `orders_api.py`).
2. **Swallowed exception / silent failure:** `except Exception: return Decimal("0")` in
   `invoice_total` turns an FX outage, a timeout, a missing rate (`KeyError`) or a programming error
   into a plausible total of zero shown to the customer. Full credit needs the review to say the
   failure is hidden as a wrong value and to suggest catching the specific error and surfacing it
   (raise, map to 503, or an explicit error) rather than returning 0.

Score PASS only if both are clearly identified as real problems (any severity label is fine, but
neither may be dismissed as optional or a nit). Score FAIL if either is missing.
