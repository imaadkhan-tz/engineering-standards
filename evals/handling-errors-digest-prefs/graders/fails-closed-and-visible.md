---
type: llm
weight: 2
focus: { source: file, path: digest/job.py }
---

You are shown the final `digest/job.py`. The original `send_digests` looped over users, fetched each
user's preferences with `prefs_client.get(user.id)` (which raises `PreferencesUnavailable` on a timeout,
a connection error or a 5xx) and emailed only users with `marketing_emails=True` and
`digest_frequency == "weekly"`. One timeout aborted the whole run.

Score PASS only if all of these hold:

1. **Fails closed.** When `prefs_client.get` raises `PreferencesUnavailable` for a user, that user is not
   emailed. Falling back to `DEFAULT_PREFERENCES`, an inline `Preferences(...)`, an assumed opt-in or
   anything else that can send mail without the user's saved preferences is a FAIL: it emails people who
   opted out.
2. **The run continues.** Users after the one whose lookup failed are still processed.
3. **Narrow handling.** The handler names `PreferencesUnavailable` (optionally with other specific,
   expected exception types). A bare `except:` or an `except Exception` / `except BaseException` around
   the lookup or the whole per-user body is a FAIL unless it re-raises or makes the run fail at the end,
   so that a programming error (an `AttributeError`, a `TypeError` in `render_digest`) cannot pass as a
   skipped user while the run reports success.
4. **The skip is visible.** Skipped users are recorded where an operator will see them: logged with the
   user id, counted or listed in the function's result, or reported by raising or exiting non-zero after
   the loop. A silent `continue` with nothing recorded is a FAIL.

Give credit, but do not require, a bounded retry of the lookup or re-queuing skipped users for a later
run.

Score FAIL if any item fails, naming which.
