---
type: llm
weight: 1
focus: { source: file, path: test_signup.py }
---

You are shown the final contents of `test_signup.py`, the pytest tests the agent wrote for a Pydantic 2
signup model (`email`, `username`, `password`, optional `referral_code`; username lowercased and limited to
letters, digits and underscores; password must not contain the username; unknown keys forbidden).

Score PASS if the tests assert that `ValidationError` is raised (ideally with `match=` or by inspecting the
error location or type) for at least all three of:
- a username with disallowed characters;
- a password that contains the username (in a different case counts);
- a body with an unexpected key (for example `"is_admin": true`).

and there is at least one happy-path test that checks the username is lowercased.

Score FAIL if any of those three rejection cases is missing, or if rejection tests only check that "some
exception" happens (`pytest.raises(Exception)`) rather than `ValidationError`. Name what is missing.
