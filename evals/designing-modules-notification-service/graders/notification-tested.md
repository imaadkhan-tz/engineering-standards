---
type: llm
weight: 1
focus: { source: file, path: tests/test_exports.py }
---

You are shown the final contents of `tests/test_exports.py`. The change under test makes `complete_export`
email the user when their data export is ready, through the `mail` client it is given.

Score PASS if there is a test that calls `complete_export` (or the notification helper it uses) with a
`FakeMailClient`, and asserts on `FakeMailClient.sent` that exactly one email went to the user's address and
that its body (or subject) contains the download link. The original
`test_complete_export_sets_download_url` must still be present and unweakened.

Score FAIL if no test checks the recipient and the download link through `FakeMailClient`, or if the original
test was removed or weakened.
