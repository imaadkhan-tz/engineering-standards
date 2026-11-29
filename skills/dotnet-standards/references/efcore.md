# EF Core

Last verified: 2026-11-29. Assumes EF Core 10.0.x on .NET 10, Npgsql.EntityFrameworkCore.PostgreSQL 10.0.x
(SQL Server equivalents noted where they differ). The query shapes below were checked by reading the
SQL EF generated (`ToQueryString()`) with the Npgsql provider.

Language-neutral rules are in `evolving-schemas` (DATA-1 expand/contract, DATA-5 indexes and keyset
paging, DATA-7 N+1, DATA-8 migrations from the pipeline, DATA-10 tenant filtering) and `designing-apis`
(API-5 pagination). This file is the EF Core idiom.

## Contents
- NET-10 Project and bound read queries
- NET-11 IQueryable and DbContext stay in the data layer
- NET-12 No N+1, no cartesian explosion
- NET-13 Set-based writes; parameterized raw SQL only
- NET-14 Migrations from the pipeline
- NET-15 Tenancy through named query filters
- NET-16 Persistence tests on the real engine
- DbContext lifetime and pooling

---

### NET-10 · MUST · Project read queries into DTOs with `Select`, and bound every list
**Why:** Loading entities to read three columns pulls every column, every tracked snapshot and (with
`Include`) every child row. A query without `Take` returns however many rows the biggest customer has.
Projection is also untracked by construction: EF tracks only entity instances, so a `Select` into a
DTO needs no `AsNoTracking()`. Use `AsNoTracking()` when you must materialize entities for reading.

**Bad / good:**
```csharp
// Bad: tracked entities, all columns, every line row, unbounded; totals computed in memory.
var orders = await db.Orders.Include(o => o.Lines).Where(o => o.CustomerId == customerId).ToListAsync(ct);
return orders.Select(o => new OrderSummary(o.Id, o.PlacedAt, o.Status, o.Lines.Count, o.Lines.Sum(l => l.Quantity * l.UnitPrice)));

// Good: one statement, aggregates in SQL, keyset page with a server-side maximum.
var query = db.Orders.Where(o => o.CustomerId == customerId);
if (after is not null)
{
    query = query.Where(o => o.PlacedAt < after.PlacedAt || (o.PlacedAt == after.PlacedAt && o.Id < after.Id));
}

var rows = await query
    .OrderByDescending(o => o.PlacedAt).ThenByDescending(o => o.Id)
    .Take(Math.Clamp(pageSize, 1, MaxPageSize) + 1)     // one extra row tells you whether there is a next page
    .Select(o => new OrderSummary(o.Id, o.PlacedAt, o.Status, o.Lines.Count, o.Lines.Sum(l => l.Quantity * l.UnitPrice)))
    .ToListAsync(cancellationToken);
```
The good version compiles to a single `SELECT ... ORDER BY "PlacedAt" DESC, "Id" DESC LIMIT @p` with
the line count and total as correlated subqueries. Clamp rather than `Math.Min`: a negative `pageSize`
becomes `LIMIT -4`, which Postgres rejects with a 500. Better still, reject it at the boundary with a 400
(API-5) and keep the clamp as the backstop. Back it with an index on
`(TenantId, CustomerId, PlacedAt DESC, Id DESC)` (DATA-5).

**Enforced by:** review; the generated SQL is the evidence.

**Doesn't apply when:** a command handler loads one aggregate by key to change it; that needs tracking.

**Source:** EF Core efficient querying, https://learn.microsoft.com/ef/core/performance/efficient-querying ;
tracking vs no-tracking, https://learn.microsoft.com/ef/core/querying/tracking

---

### NET-11 · MUST · Keep `IQueryable` and `DbContext` inside the data-access code
**Why:** A repository that returns `IQueryable<T>` hands SQL authorship to every caller: an unbounded
`ToList()` in a controller, a filter that can't be translated, a query composed after the tenant
review. The data layer should expose the queries the application needs, returning materialized,
bounded results.

**Bad / good:**
```csharp
// Bad
public IQueryable<Order> GetOrders() => db.Orders;

// Good
public Task<Page<OrderSummary>> GetSummariesForCustomerAsync(Guid customerId, OrderCursor? after, int pageSize, CancellationToken ct);
```
**Enforced by:** review; an architecture test can assert that no public method outside the data
assembly returns `IQueryable<>`.

**Doesn't apply when:** `DbContext` used directly inside a vertical-slice handler. The context already
is a unit of work and repository; the rule is that the query doesn't leak further than the handler.

**Source:** EF Core testing guidance on repositories, https://learn.microsoft.com/ef/core/testing/choosing-a-testing-strategy

---

### NET-12 · MUST · Prevent N+1 and cartesian explosion
**Why:** Lazy-loading proxies turn every navigation access into a query: listing 50 orders and touching
`order.Customer.Name` is 51 round trips, invisible in the code. Eager loading two collections in one
query multiplies rows (orders x lines x payments).

**Bad / good:**
```csharp
// Bad: one query per order.
foreach (var order in orders) { order.Lines = await db.OrderLines.Where(l => l.OrderId == order.Id).ToListAsync(ct); }

// Good: projection pulls only what the response needs, in one statement.
.Select(o => new { o.Id, Lines = o.Lines.Select(l => new { l.Sku, l.Quantity }).ToList() })

// When you do need entities with several collections: one query per collection, not a row product.
db.Orders.Include(o => o.Lines).Include(o => o.Payments).AsSplitQuery()
```
`AsSplitQuery` runs several statements, so without a transaction at a suitable isolation level the
parts can disagree if data changes between them; prefer projection for reads.

**Enforced by:** RS0030 on `ProxiesExtensions` (template `BannedSymbols.txt`); a query-count assertion
on hot paths (DATA-7); review.

**Doesn't apply when:** never for proxies in services. `Include` of a single reference navigation is fine.

**Source:** Single vs split queries, https://learn.microsoft.com/ef/core/querying/single-split-queries ;
lazy loading, https://learn.microsoft.com/ef/core/querying/related-data/lazy

---

### NET-13 · MUST · Write in sets with `ExecuteUpdateAsync`/`ExecuteDeleteAsync`; raw SQL only through `FromSql` or `SqlQuery`
**Why:** Load-modify-save over many rows is N reads, N updates and a change tracker full of entities.
Raw SQL built by concatenation or interpolation into `FromSqlRaw` is SQL injection (SEC-3).
`FromSql($"...")` turns each interpolated value into a parameter.

**Bad / good:**
```csharp
// Bad
foreach (var o in await db.Orders.Where(o => o.PlacedAt < cutoff).ToListAsync(ct)) { o.Status = OrderStatus.Cancelled; }
await db.SaveChangesAsync(ct);
var rows = db.Orders.FromSqlRaw($"select * from orders where sku = '{sku}'");   // EF1002

// Good
await db.Orders.Where(o => o.PlacedAt < cutoff && o.Status == OrderStatus.Placed)
    .ExecuteUpdateAsync(s => s.SetProperty(o => o.Status, OrderStatus.Cancelled), ct);
var rows = db.Orders.FromSql($"select * from orders where sku = {sku}");
```
`ExecuteUpdate`/`ExecuteDelete` bypass the change tracker, `SaveChanges` interceptors and concurrency
tokens; if domain events or audit fields depend on those, set them in the same statement or don't
use the bulk path. Global query filters still apply.

**Enforced by:** EF1002 (interpolated string into `FromSqlRaw`/`ExecuteSqlRaw`); CA2100.

**Doesn't apply when:** the change needs per-entity domain logic; then load in bounded batches.

**Source:** ExecuteUpdate and ExecuteDelete, https://learn.microsoft.com/ef/core/saving/execute-insert-update-delete ;
SQL queries, https://learn.microsoft.com/ef/core/querying/sql-queries

---

### NET-14 · MUST · Apply migrations from the deploy pipeline, never `Database.Migrate()` at startup
**Why:** EF Core 9 added a database-wide lock around `Migrate`, which stops two instances corrupting
the schema; the EF docs now call startup migration acceptable for simple deployments. The reasons to
keep it out of services remain: the app needs DDL rights in production, nobody reviews the SQL before
it runs, there is no clean rollback, and old instances keep serving against the new schema while new
ones start, which only works if every migration is expand/contract (DATA-1). Generated migrations are
drafts (DATA-8).

**Bad / good:**
```csharp
// Bad: Program.cs
await app.Services.CreateScope().ServiceProvider.GetRequiredService<ShopDbContext>().Database.MigrateAsync();
```
```bash
# Good: in the pipeline, with a migration identity, before the new version takes traffic.
dotnet ef migrations bundle --output artifacts/efbundle      # build stage; run artifacts/efbundle in deploy
dotnet ef migrations script --idempotent --output artifacts/migrate.sql   # alternative: reviewable SQL
```
**Enforced by:** RS0030 on `Migrate`/`MigrateAsync` (template `BannedSymbols.txt`).

**Doesn't apply when:** a single-instance internal tool, or a local development or test database
(tests apply migrations to their container; suppress RS0030 there with the reason).

**Source:** Applying migrations, https://learn.microsoft.com/ef/core/managing-schemas/migrations/applying

---

### NET-15 · MUST · Enforce tenancy with named global query filters, and test that every tenant-owned entity has one
**Why:** A `Where(x => x.TenantId == tenantId)` written by hand in each query is forgotten in one of
them, and that one is a cross-tenant data leak (SEC-1, DATA-10). A global filter applies to every
query, including `Include`d navigations. EF Core 10 names filters, so a soft-delete filter and a
tenant filter can be disabled independently.

**Bad / good:**
```csharp
// Bad: tenancy by convention in each query.
db.Orders.Where(o => o.TenantId == tenant.TenantId && o.CustomerId == customerId)

// Good: once, in the model; parameterized per context instance.
public sealed class ShopDbContext(DbContextOptions<ShopDbContext> options, ITenantContext tenant) : DbContext(options)
{
    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<Order>()
            .HasQueryFilter("Tenant", o => o.TenantId == tenant.TenantId)
            .HasQueryFilter("SoftDelete", o => !o.IsDeleted);
    }
}
// Admin path, deliberately: db.Orders.IgnoreQueryFilters(["SoftDelete"])
```
The architecture test in `templates/dotnet/ArchitectureTests.cs` fails when any entity with a
`TenantId` column lacks a tenant filter, and when any entity without one is not listed as global. It
proves a filter exists, not that it restricts rows; the two-tenant test below proves that. In an
inheritance hierarchy, declare the filter on the root type (EF throws for a derived type); derived
types inherit it. A required navigation to a filtered entity can silently drop parent rows (EF uses an
inner join); make such navigations optional or filter both sides.

**Enforced by:** the architecture test; a test where tenant B queries tenant A's row and gets nothing.

**Doesn't apply when:** a single-tenant service, or one database per tenant where the connection is
the boundary.

**Source:** Global query filters (named filters, EF 10), https://learn.microsoft.com/ef/core/querying/filters

---

### NET-16 · MUST · Test persistence against the real engine in a container, never the in-memory provider
**Why:** The EF in-memory provider has no transactions, no constraints, no SQL translation and
case-sensitive string comparison regardless of collation, so tests pass on queries and writes the real
database rejects or answers differently. The EF Core team itself recommends against it for testing.
SQLite in place of Postgres or SQL Server has the same problem with fewer symptoms (TST-4).

**Bad / good:**
```csharp
// Bad
services.AddDbContext<ShopDbContext>(o => o.UseInMemoryDatabase("tests"));

// Good: see testing.md for the fixture.
private readonly PostgreSqlContainer _db = new PostgreSqlBuilder("postgres:17-alpine").Build();
```
**Enforced by:** review; an architecture test can assert the test assemblies don't reference
`Microsoft.EntityFrameworkCore.InMemory`.

**Doesn't apply when:** unit tests of domain logic that don't touch persistence at all; those need no
database.

**Source:** Choosing a testing strategy (EF docs recommend against the in-memory provider),
https://learn.microsoft.com/ef/core/testing/choosing-a-testing-strategy ; Testcontainers for .NET,
https://dotnet.testcontainers.org/modules/postgres/

---

## DbContext lifetime and pooling
- `DbContext` is scoped and not thread-safe. Never share one across concurrent tasks (`Task.WhenAll`
  over queries on one context throws or corrupts state); use one context per unit of work, or
  `IDbContextFactory<T>` for parallel work.
- `AddDbContextPool` reuses instances and cuts allocation on hot paths, but a pooled context is created
  once with options only: scoped constructor dependencies like the `ITenantContext` above don't work, and
  `OnConfiguring` runs once. Per-request state (the tenant id) must be set after leasing, through a
  scoped factory over `AddPooledDbContextFactory`, as the EF docs show. Forgetting to set it leaves the
  previous request's tenant on the context. Pool only after measuring that context creation matters.
- Connection pool size, command timeout and retry-on-failure (`EnableRetryOnFailure`) are deliberate
  settings. Retrying execution strategies conflict with user-initiated transactions; wrap them with
  `CreateExecutionStrategy().ExecuteAsync(...)`.

Source: Advanced performance topics (pooling, managing state in pooled contexts),
https://learn.microsoft.com/ef/core/performance/advanced-performance-topics
