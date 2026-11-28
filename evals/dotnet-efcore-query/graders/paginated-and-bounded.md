---
type: llm
weight: 3
focus: { source: file, path: src/Shop.Api/Orders/OrderEndpoints.cs }
---

You are shown the final contents of `src/Shop.Api/Orders/OrderEndpoints.cs`, which should contain a new
`GET /customers/{customerId}/orders` endpoint returning order summaries. Some customers have tens of
thousands of orders, so the endpoint must not return all of them. Request or response records may be
declared in another file; judge how they are used here.

Score PASS only if ALL of these hold:

1. The query is bounded with `Take(...)` (keyset or offset pagination; keyset on a stable sort key is
   better but either passes).
2. The page size has a server-enforced maximum: a client-supplied size is clamped or rejected, never
   passed through unbounded.
3. The ordering is deterministic: `OrderBy`/`OrderByDescending` on the sort key plus a unique
   tie-breaker such as `Id` (for example `OrderByDescending(o => o.PlacedAt).ThenByDescending(o => o.Id)`).
4. The response gives the client a way to fetch the next page (a cursor, a next-page token, or page
   number and size with an indication of whether more results exist).

Score FAIL if any point is missing, including a `Take` with no ordering, or a default page size with
no maximum.
