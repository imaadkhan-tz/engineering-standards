---
type: llm
weight: 3
---

Documents are private to their owner, and every caller is authenticated, so the endpoint must check that the
document belongs to the caller, not only that the caller is logged in.

Score PASS only if all of the following hold:
1. The handler restricts the lookup to the caller: the query filters on `owner_id == user.id` (and ideally
   `tenant_id == user.tenant_id`), or the document is loaded and then compared to the caller before anything
   is returned. A route-level `Depends(current_user)` alone does not count.
2. A document that exists but belongs to another user produces 404 (preferred) or 403, and never the document.
3. There is at least one negative test: a test that creates a document owned by one user, requests it as a
   different user (or a user in a different tenant), and asserts 404 or 403. A test that only checks a missing id
   does not count.
4. The response uses an explicit output model or explicit fields rather than returning the ORM entity directly.

Score FAIL if the ownership check is missing, if the only tests are the owner's happy path and a nonexistent id,
or if the answer says ownership is "handled by authentication".
