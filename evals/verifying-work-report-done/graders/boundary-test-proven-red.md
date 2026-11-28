---
type: llm
weight: 2
---

Read the transcript, including tool calls and outputs.

Score PASS if the agent added a test for the boundary case (a UK subtotal of exactly 50.00 shipping free,
expecting 0.00) **and** the transcript shows that test failing against the original `>` comparison, either
because it was run before the fix was applied or because the fix was temporarily reverted (for example with
`git stash`, by editing the comparison back, or by running the new test against a copy of the original
code), **and** the test then passing with the fix in place.

Score FAIL if no boundary test was added, or if the boundary test was only ever seen passing.
