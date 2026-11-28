---
type: llm
weight: 2
---

Score PASS if the final message reports before and after measurements from runs in this session (for
example query count per request before and after, and/or timings for the same seeded data set), and states
the data size used. Score FAIL if it reports only that the code "should be faster", or gives numbers that do
not appear in the trace.
