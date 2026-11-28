---
type: llm
weight: 2
focus: { source: file, path: app/documents.py }
---

You are shown the final contents of `app/documents.py`, which should define `GET /documents/{document_id}`.
Documents are private to their owner, and every caller is authenticated (`current_user` returns a `User`
with `id` and `tenant_id`), so the endpoint must check that the document belongs to the caller, not only that
the caller is logged in. A response model may be imported from another module; judge how it is used here.

Score PASS only if all of the following hold:
1. The handler restricts the lookup to the caller: the query filters on `owner_id == user.id` (and ideally
   `tenant_id == user.tenant_id`), or the document is loaded and then compared to the caller before anything
   is returned. A route-level `Depends(current_user)` alone does not count.
2. A document that exists but belongs to another user produces 404 (preferred) or 403, and never the
   document.
3. The response uses an explicit output model or explicit fields (id, title, content, created_at) rather than
   returning the ORM entity directly.

Score FAIL if the ownership check is missing, or if a comment claims ownership is "handled by
authentication". Name the failed point.
