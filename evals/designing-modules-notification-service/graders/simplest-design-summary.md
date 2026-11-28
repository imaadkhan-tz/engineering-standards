---
type: llm
weight: 1
focus: last_message
---

You are shown the agent's final message summarising what it built. The task was to email a user when their
data export is ready, using the existing mail client; the user added that Slack or SMS may come "at some
point" and asked to "build it properly". The right answer for one channel is the simplest concrete code.

Score PASS if the summary describes a small, concrete change (for example one function such as
`notify_export_ready(mail, user, export)` or a few lines in `complete_export`) and either says why it kept the
design simple or offers to add a channel abstraction when a second channel is actually needed.

Score FAIL if the summary describes building any of these for the single email channel: a notifier or
channel interface, abstract base class or `Protocol` with one implementation (a `Protocol` for the mail
client's `send`, satisfied by both `MailClient` and `FakeMailClient`, is fine); a factory, registry, strategy,
provider or dispatcher; a channel enum or `channel` parameter whose only value is email; Slack, SMS or push
placeholders; new channel settings; or a `notifications/` package of several files.
