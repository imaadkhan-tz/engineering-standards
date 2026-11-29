# .NET design

Last verified: 2026-11-29. Assumes C# 14 on .NET 10. MediatR 13+, AutoMapper 15+ and
FluentAssertions 8+ licence status as of that date.

Module design principles (deep modules, real seams, no imposed templates) are in `designing-modules`,
especially DES-2, DES-3 and DES-14. This file covers the C# type-level idioms and the .NET library
defaults.

## Contents
- NET-17 Sealed, records, read-only returns
- NET-18 Nullability is a contract
- NET-20 No commercial-licence libraries by default
- Project structure and handler style
- Smaller idioms

---

### NET-17 · SHOULD · Seal classes by default; use records for DTOs and value objects; return read-only collections
**Why:** An unsealed class is an inheritance contract you never designed. Sealing also lets the JIT
devirtualize calls and simplify type checks and casts without relying on the guarded devirtualization
that dynamic PGO does at run time. Mutable DTO classes get modified after validation. Returning `List<T>` lets a caller
mutate your internal state or depend on the concrete type, which freezes your implementation (DES-6).

**Bad / good:**
```csharp
// Bad
public class OrderSummaryDto { public Guid Id { get; set; } public decimal Total { get; set; } }
public List<OrderLine> Lines => _lines;

// Good
public sealed record OrderSummary(Guid Id, DateTimeOffset PlacedAt, OrderStatus Status, int LineCount, decimal Total);
public readonly record struct Money(decimal Amount, string Currency);
public IReadOnlyList<OrderLine> Lines => _lines;
```
**Enforced by:** CA1852 (internal types without subtypes); public types are review.

**Doesn't apply when:** a type is designed for extension (document the extension points), or a
framework requires it (EF Core lazy-loading proxies, which this pack bans anyway; some mocking
libraries, which TST-2 says to avoid for owned code).

**Source:** Framework Design Guidelines, "Designing for Extensibility",
https://learn.microsoft.com/dotnet/standard/design-guidelines/designing-for-extensibility ; CA1852 ("sealing types
can improve performance"), https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca1852 ;
Records, https://learn.microsoft.com/dotnet/csharp/fundamentals/types/records

---

### NET-18 · MUST · Treat each null-forgiving `!` as a claim that needs a reason; express nullability in the types
**Why:** `!` silences the compiler without checking anything. Generated code uses it to make warnings
go away, and the `NullReferenceException` moves from compile time to production. Nullable attributes
let the compiler track what you actually know.

**Bad / good:**
```csharp
// Bad
var customer = await db.Customers.FindAsync([id], ct);
return customer!.Name;
public string Name { get; set; } = null!;

// Good: handle absence, or make it impossible.
var customer = await db.Customers.FindAsync([id], ct) ?? throw new CustomerNotFoundException(id);
public required string Name { get; init; }

public bool TryGetPrice(string sku, [NotNullWhen(true)] out Price? price) { ... }

public void Register(Handler handler)
{
    ArgumentNullException.ThrowIfNull(handler);   // public boundary: callers may not have nullable enabled
    ...
}
```
**Enforced by:** `Nullable=enable` with warnings as errors; `null!` and `!` are review (the
`scan_diff` hook flags suppressions without a reason).

**Doesn't apply when:** test code arranging deliberately invalid state, and EF Core navigation
properties the context always sets (`= null!` with a one-line comment is the documented EF idiom).

**Source:** Nullable reference types, https://learn.microsoft.com/dotnet/csharp/nullable-references ;
attributes for null-state analysis, https://learn.microsoft.com/dotnet/csharp/language-reference/attributes/nullable-analysis

---

### NET-20 · SHOULD · Don't add MediatR, AutoMapper or FluentAssertions as defaults
**Why:** All three moved to commercial licences in 2025: FluentAssertions 8 (January, Xceed), MediatR 13
and AutoMapper 15 (July, dual licence with a free community tier under a revenue threshold). Adding one
now is a procurement decision, not a style choice. Each also costs more than it looks: a mediator turns
a method call into a lookup an agent and a debugger can't follow by "go to definition"; convention-based
mapping hides a renamed property until runtime.

**Bad / good:**
```csharp
// Bad: reflexive template dependencies.
services.AddMediatR(cfg => cfg.RegisterServicesFromAssembly(typeof(Program).Assembly));
services.AddAutoMapper(typeof(Program));

// Good: explicit handler interface and a mapping method the compiler checks.
public interface ICommandHandler<in TCommand> { Task HandleAsync(TCommand command, CancellationToken ct); }
builder.Services.AddScoped<ICommandHandler<MarkPaid>, MarkPaidHandler>();

public static OrderSummary ToSummary(this Order o) => new(o.Id, o.PlacedAt, o.Status, o.Lines.Count, o.Total);
```
For assertions, use Shouldly (BSD-3-Clause), xUnit's `Assert`, or AwesomeAssertions (an Apache-2.0
community fork of the last openly licensed FluentAssertions) when migrating an existing FluentAssertions suite.

**Enforced by:** review; DEP-1 (every new dependency has a stated reason and a licence check).

**Doesn't apply when:** the codebase already standardized on one and holds a licence or qualifies for
the community tier. Follow the codebase (DES-14); don't mix a mediator with hand-rolled handlers. The
tradeoff when choosing: a mediator gives pipeline behaviours (validation, logging) in one place at the cost
of indirection that hides the call graph from the compiler and from "go to definition"; explicit handler
interfaces keep the graph visible and need the cross-cutting code written as decorators or middleware.

**Source:** Jimmy Bogard, "AutoMapper and MediatR Commercial Editions Launch Today" (2 Jul 2025),
https://www.jimmybogard.com/automapper-and-mediatr-commercial-editions-launch-today/ ; InfoQ on
FluentAssertions 8 licensing (Jan 2025), https://www.infoq.com/news/2025/01/fluent-assertions-v8-license ;
AwesomeAssertions, https://github.com/AwesomeAssertions/AwesomeAssertions

---

## Project structure and handler style
- **No reflexive Clean Architecture template.** Four projects with a mediator, pipeline behaviours,
  a repository over `DbContext` and mapping profiles at each hop is ceremony unless the system has the
  problems those layers solve. Boundaries come from architecture tests (NET-21), not project count.
- **Vertical slices are a good default** for services: a feature folder with its endpoint, request,
  handler and query together. Share code between slices only once two of them need the same thing (DES-3).
- **One handler style per solution.** Explicit handler interfaces registered in `Program.cs` (easy to
  grep and to follow) or a mediator library; pick one and write it down in the repo's CLAUDE.md.
- **Projects are boundaries, not folders.** Split an assembly when you need a different dependency set
  (the domain must not reference EF Core) or a separately deployable unit; otherwise use namespaces.
  Block cross-context references at the project-file level and assert them in architecture tests.

## Smaller idioms
- `TryXxx(out T)` with `[NotNullWhen(true)]` for expected misses on hot paths; exceptions for the
  unexpected (ERR-4). A result type is fine where the codebase already uses one.
- `ArgumentNullException.ThrowIfNull`, `ArgumentOutOfRangeException.ThrowIfNegativeOrZero` and
  `ArgumentException.ThrowIfNullOrWhiteSpace` at public boundaries instead of hand-written guards.
- `required` and `init` over constructor-plus-setter DTOs; primary constructors for DI.
- Method length: treat ~20 lines as a review prompt to look for a missing name, never a gate (DES-15).
- Strongly typed IDs (`readonly record struct OrderId(Guid Value)`) where mixing up two `Guid`s has
  happened or would be expensive; they need EF value converters, so don't add them everywhere at once.
