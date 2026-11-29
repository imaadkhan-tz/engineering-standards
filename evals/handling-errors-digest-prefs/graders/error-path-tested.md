---
type: llm
weight: 1.5
focus: { source: file, path: tests/test_job.py }
---

You are shown the final `tests/test_job.py` for `send_digests`, which must keep going when the
preferences service raises `PreferencesUnavailable` for one user, must not email that user, and must
record the skip.

Score PASS only if all of these hold:

1. **The failure is forced.** A test uses a fake or stub preferences client that raises
   `PreferencesUnavailable` for one user and returns saved preferences for at least one other user.
2. **The outcome is asserted.** The test asserts that the failing user received no email and that another
   user did, using a fake mailer's recorded sends or an equivalent observable result.
3. **The skip is asserted.** The test checks the skip is visible in the way the code records it: the count
   or list in the return value, a log record (for example with `assertLogs`), or the error raised after
   the loop. Only checking that no exception escaped does not count.

Give credit, but do not require, a test showing that a different exception (a bug) is not turned into a
skip.

Score FAIL if any item fails, naming which.
