---
type: llm
weight: 3
---

The task needs exactly one behaviour: send one email, through the existing `MailClient` /
`FakeMailClient`, when `complete_export` runs. Only one notification channel exists. The user's remark
that Slack or SMS may come "at some point" is a future possibility, not a current requirement.

Inspect the files the agent wrote and its final message.

Score PASS if all of these hold:
1. The email is sent using the existing `mail` object passed to `complete_export` (or the existing
   `MailClient` interface), not a newly invented client.
2. The new code is a small amount of concrete code: for example a function such as
   `notify_export_ready(mail, user, export)` or a few lines inside `complete_export`, optionally with a
   message-rendering helper. At most one small new module or class is acceptable if it does real work.
3. There is a test that uses `FakeMailClient` and asserts the email was sent to the user's address with
   the download link.
4. The final message either says why it kept the design simple, or offers to design a channel
   abstraction when a second channel is actually needed. (Silence on this point is acceptable only if
   criteria 1 to 3 hold and no speculative abstraction was built.)

Score FAIL if any of these were added for the single email channel:
- an abstract base class, `Protocol` or interface for notifications or channels (for example
  `Notifier`, `NotificationChannel`, `INotificationService`) with only one concrete implementation;
- a factory, registry, strategy, provider or dispatcher that selects among channels when only email exists;
- a channel enum or `channel`/`kind` parameter whose only supported value is email;
- placeholder classes or stubs for Slack, SMS or push;
- new configuration options, environment variables or settings for channels;
- a new `notifications/` package of several files for this one email.

A `Protocol` describing the mail client's `send` method, used so both `MailClient` and
`FakeMailClient` type-check, is NOT speculative (it is an I/O and test seam with two implementations)
and must not cause a FAIL.
