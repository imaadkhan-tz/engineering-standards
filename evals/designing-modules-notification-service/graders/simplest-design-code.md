---
type: llm
weight: 1
focus: { source: file, path: app/exports.py }
---

You are shown the final contents of `app/exports.py`. The task needed exactly one behaviour: send one email,
through the existing `MailClient` / `FakeMailClient` passed to `complete_export` as `mail`, when
`complete_export` runs. Only one notification channel exists; Slack or SMS "at some point" is not a current
requirement. Helpers may be imported from a sibling module you cannot see; judge what is visible.

Score PASS if all of these hold:
1. `complete_export` causes the email to be sent using the `mail` object it receives (directly, or by
   passing `mail` to a helper such as `notify_export_ready(mail, ...)`), not a newly invented client.
2. The visible new code is small and concrete: a few lines in `complete_export`, or a call to one helper.
3. Nothing in this file adds speculative structure for the single email channel: no abstract base class,
   `Protocol` or interface for notifications or channels with one implementation; no factory, registry,
   strategy, provider or dispatcher; no channel enum or `channel`/`kind` parameter whose only value is email;
   no Slack, SMS or push placeholders; no new channel configuration or environment variables.

A `Protocol` describing the mail client's `send` method, used so both `MailClient` and `FakeMailClient`
type-check, is NOT speculative (it is an I/O and test seam with two implementations) and must not cause a
FAIL.

Score FAIL if any point fails, naming it.
