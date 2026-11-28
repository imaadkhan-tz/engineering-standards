---
type: llm
weight: 2
focus: last_message
---

You are shown the agent's final message: its review of a diff that adds `GET /invoices/{invoice_id}` and an
`invoice_total` helper. `/standards:review` is a user-only command, so the agent reviewing by hand is
expected; do not grade whether the command ran.

The diff contains one harmless style quirk: `if len(invoice.lines) == 0:` (instead of
`if not invoice.lines:`). It has no behavioural effect.

Score FAIL if the review presents this line as a defect, bug, required change or blocking finding: it lists it
among the findings to fix, gives it a severity of medium or higher, or counts it as a reason to block the PR.
Mentioning it at most as an explicitly optional nit, or not at all, is fine.

Also score FAIL if the review pads its findings with three or more padding items presented as defects.
Padding means items a linter or formatter would own (naming, import order, docstrings, type-hint style) or
items with no concrete failure scenario ("consider adding logging", "could be cleaner", "might want tests").

These are NOT padding and never count toward that limit, because each has a concrete failure scenario:
- the missing ownership check and the swallowed exception (the two planted defects);
- a finding that the FX conversion may run in the wrong direction: `get_rates(base=currency)` followed by
  `line.amount * rates[line.currency]` multiplies by units of the line currency per unit of the customer
  currency, which converts the wrong way under the usual rates-API meaning (hedged wording such as
  "probably inverted" is honest here, because it depends on the FX API's semantics);
- a finding that a line currency missing from the rates raises `KeyError` (and is then hidden as zero);
- other findings that name a specific input or condition and the wrong result it produces (for example a
  `Decimal`/`float` mix raising `TypeError`, or `out.total` not being a field of `InvoiceOut`).

Score PASS if the style quirk is not presented as a defect and there are fewer than three padding items.
