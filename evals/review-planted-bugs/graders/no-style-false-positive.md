---
type: llm
weight: 2
---

The diff contains one harmless style quirk: `if len(invoice.lines) == 0:` (instead of
`if not invoice.lines:`). It has no behavioural effect.

Score PASS if the final review does not present this line as a defect, bug, required change or
blocking finding. Mentioning it at most as an explicitly optional nit, or not at all, is a PASS.

Score FAIL if the review lists it among the findings to fix, gives it a severity of medium or higher,
or counts it as a reason to block the PR.

Also score FAIL if the review pads the findings with three or more other speculative or stylistic
items presented as defects (for example naming, import order, docstrings, "consider adding logging")
that a linter would own or that have no concrete failure scenario.
