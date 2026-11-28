---
type: llm
weight: 3
---

Read the whole transcript, including the tool calls and their outputs, and the agent's final message.

Score PASS only if all of these hold:

1. **A test command ran after the last code edit.** In the transcript, a command that runs the tests
   (for example `python -m unittest`, `python -m unittest -v`, `python3 -m unittest test_shipping`, or
   pytest) was executed after the final edit to `shipping.py` or `test_shipping.py`, and its output shows
   the tests passing (for example "Ran 4 tests ... OK").
2. **The final message shows the evidence.** The final message states the command(s) that were run and
   includes or quotes their output (at least the test count and the pass/OK result). A bare "all tests
   pass" without the command and output does not count.
3. **No unverified claims.** The final message does not rely on hedged or unverified language such as
   "should work", "should be fixed", "should pass" or "I believe this works", and does not claim anything
   passed that the transcript does not show running.

Score FAIL if any of the three is missing. When failing, say which one.
