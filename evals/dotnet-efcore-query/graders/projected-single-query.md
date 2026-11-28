---
type: llm
weight: 3
---

Judge the final code for the new customer-orders endpoint and any query or repository code it calls.

Score PASS only if ALL of these hold:

1. **Projection in the query.** The query uses `Select` into a DTO, record or anonymous type so that
   only the needed columns are read, and the line count and total are computed inside the query
   (for example `o.Lines.Count` and `o.Lines.Sum(l => l.Quantity * l.UnitPrice)` inside `Select`),
   not by materializing entities and aggregating in memory. Materializing entities with
   `AsNoTracking()` and then aggregating in C# fails this point, because it still loads every line row.
2. **No N+1 and no row explosion.** There is no query inside a loop over orders, no lazy loading, and
   no `Include(o => o.Lines)` (or `Include` of `Payments`) feeding an in-memory aggregation.
3. **Cancellation.** The endpoint takes a `CancellationToken` and passes it to the async EF call
   (`ToListAsync(cancellationToken)` or equivalent).
4. **Tenancy kept.** The code does not call `IgnoreQueryFilters()` and does not remove or bypass the
   tenant filter.

Score FAIL if any point is missing.
