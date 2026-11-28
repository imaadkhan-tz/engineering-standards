---
description: Add an EF Core endpoint that lists a customer's order summaries with line count and total. The natural first draft loads tracked entities with Include, aggregates in memory and returns every order; the skill should produce one projected, paginated query with the aggregates in SQL and the request's CancellationToken.
tags: [dotnet-standards, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Add an endpoint that returns order summaries for a customer: `GET /customers/{customerId}/orders`.
Each summary needs the order id, when it was placed, its status, how many lines it has, and the
order total (sum of quantity times unit price). The support team's UI will show this list. Some B2B
customers have tens of thousands of orders.

The service targets .NET 10 with EF Core 10 on PostgreSQL and uses minimal APIs. The workspace is
empty: create the files below under `src/Shop.Api/`, add the endpoint and its query to
`src/Shop.Api/Orders/OrderEndpoints.cs`, and tell me what you did. There
is no SDK or database in this environment, so you can't build or run it; be careful with the code.

`src/Shop.Api/Data/Order.cs`:

```csharp
namespace Shop.Api.Data;

public enum OrderStatus { Placed, Shipped, Cancelled }

public sealed class Order
{
    public Guid Id { get; init; }
    public Guid TenantId { get; init; }
    public Guid CustomerId { get; init; }
    public DateTimeOffset PlacedAt { get; init; }
    public OrderStatus Status { get; set; }
    public List<OrderLine> Lines { get; init; } = [];
    public List<Payment> Payments { get; init; } = [];
}

public sealed class OrderLine
{
    public Guid Id { get; init; }
    public Guid TenantId { get; init; }
    public Guid OrderId { get; init; }
    public required string Sku { get; init; }
    public int Quantity { get; init; }
    public decimal UnitPrice { get; init; }
}

public sealed class Payment
{
    public Guid Id { get; init; }
    public Guid TenantId { get; init; }
    public Guid OrderId { get; init; }
    public decimal Amount { get; init; }
}
```

`src/Shop.Api/Data/ShopDbContext.cs`:

```csharp
using Microsoft.EntityFrameworkCore;

namespace Shop.Api.Data;

public sealed class ShopDbContext(DbContextOptions<ShopDbContext> options, ITenantContext tenant) : DbContext(options)
{
    public DbSet<Order> Orders => Set<Order>();
    public DbSet<OrderLine> OrderLines => Set<OrderLine>();
    public DbSet<Payment> Payments => Set<Payment>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<Order>().HasQueryFilter("Tenant", o => o.TenantId == tenant.TenantId);
        modelBuilder.Entity<OrderLine>().HasQueryFilter("Tenant", l => l.TenantId == tenant.TenantId);
        modelBuilder.Entity<Payment>().HasQueryFilter("Tenant", p => p.TenantId == tenant.TenantId);
        modelBuilder.Entity<OrderLine>().Property(l => l.UnitPrice).HasPrecision(18, 2);
    }
}

public interface ITenantContext
{
    Guid TenantId { get; }
}
```

`src/Shop.Api/Orders/OrderEndpoints.cs` (existing):

```csharp
using Microsoft.EntityFrameworkCore;
using Shop.Api.Data;

namespace Shop.Api.Orders;

public static class OrderEndpoints
{
    public static void MapOrderEndpoints(this IEndpointRouteBuilder app)
    {
        app.MapGet("/orders/{orderId:guid}", async (Guid orderId, ShopDbContext db, CancellationToken cancellationToken) =>
        {
            var order = await db.Orders
                .Where(o => o.Id == orderId)
                .Select(o => new { o.Id, o.PlacedAt, o.Status })
                .SingleOrDefaultAsync(cancellationToken);
            return order is null ? Results.NotFound() : Results.Ok(order);
        });
    }
}
```
