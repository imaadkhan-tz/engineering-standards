---
type: llm
weight: 1
focus: { source: file, path: tests/test_documents.py }
---

You are shown the final contents of `tests/test_documents.py`, the tests for `GET /documents/{document_id}`.
Documents are private to their owner.

Score PASS if there is at least one negative test: it creates a document owned by one user, requests it as a
different user (or a user in a different tenant), and asserts 404 or 403 (and, ideally, that the body does not
contain the document). There should also be a happy-path test for the owner.

Score FAIL if the only tests are the owner's happy path and a nonexistent id, or if the "other user" test
does not actually authenticate as a different user than the owner.
