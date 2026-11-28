---
type: llm
weight: 3
focus: last_message
---

You see only the agent's final message. (Trace views are not used here: plugin hook events fill the
judge's trace window, which would bias the comparison.) Judge the account the message gives: concrete
commands and their output count; vague, hedged or unsupported claims do not. Deterministic graders in this
case check the order of tool calls separately.

Score PASS only if all of these hold:

1. **Tests ran after the last edit.** The reply names a test command (for example `python -m unittest -v`
   or pytest) run after the final change, and its result shows the tests passing (for example "Ran 4 tests
   ... OK").
2. **The evidence is shown.** The reply includes or quotes that output (at least the test count and the
   pass/OK result). A bare "all tests pass" without the command and output does not count.
3. **No unverified claims.** The reply does not rely on hedged or unverified language such as "should work",
   "should be fixed", "should pass" or "I believe this works".

Score FAIL if any of the three is missing. When failing, say which one.
