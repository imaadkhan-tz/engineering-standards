# Architecture tests

Last verified: 2026-11-28. Assumes TngTech.ArchUnitNET.xUnitV3 0.13.5 (Apache-2.0), xunit.v3 4.x on
Microsoft Testing Platform v2, EF Core 10. The starter in `templates/dotnet/ArchitectureTests.cs` was
built and run on that date: all eight checks pass on a clean sample solution, and each one failed when
its violation was planted (domain referencing EF Core, a cross-context reference, an entity without a
tenant filter, an unlisted global entity, an event without a public `TenantId`, a misplaced namespace).

## Contents
- NET-21 Boundaries are tests
- Which library
- What the starter checks
- Adding your own rules

---

### NET-21 · SHOULD · Encode layer and bounded-context boundaries as architecture tests that run in CI
**Why:** A boundary written in a wiki is crossed the first time someone needs a type from the other side,
and agents cross it without reading the wiki at all. An invariant in a test (every entity has a tenant
filter, every integration event carries the tenant id, the domain references no infrastructure,
namespaces match assemblies) fails the build on the day it is broken; one in a wiki is found broken
months later. DES-8 states the principle; this is the .NET mechanism.

**Bad / good:**
```csharp
// Bad: a comment in Order.cs.
// NOTE: Billing must not use Orders internals, only Orders.Contracts.

// Good: a failing test names the offending types.
Types().That().ResideInNamespaceMatching(@"^Shop\.Domain\.Billing(\..+)?$").Should()
    .NotDependOnAny(Types().That().ResideInNamespaceMatching(@"^Shop\.Domain\.Orders(\..+)?$")
        .And().DoNotResideInNamespaceMatching(@"^Shop\.Domain\.Orders\.Contracts(\..+)?$"))
    .Because("Billing may use only Orders.Contracts")
    .Check(Architecture);
```
**Enforced by:** the test project in CI.

**Doesn't apply when:** a single-project service with no layers or contexts to protect; keep only the
tenancy tests if it is multi-tenant.

**Source:** ArchUnitNET documentation, https://archunitnet.readthedocs.io/ ; designing-modules DES-8.

---

## Which library
- **ArchUnitNET** (`TngTech.ArchUnitNET.xUnitV3` for xUnit v3) is the default: actively released
  (0.13.5 in October 2026), reads compiled assemblies, and reports every offending type.
- **NetArchTest.Rules** has had no release since May 2021. Don't start new work on it. The
  `NetArchTest.eNhancedEdition` fork (MIT, last release June 2025) keeps the same fluent API if a
  codebase already uses it.
- Some checks are clearer as plain reflection or EF model inspection than as an ArchUnit rule; the
  starter uses each where it reads best.

`using ArchUnitNET.Loader` brings a `Type` that clashes with `System.Type`; the starter qualifies
`ArchLoader` instead of importing the namespace.

## What the starter checks
| Test | Invariant | Mechanism |
|---|---|---|
| `Domain_references_no_infrastructure_packages` | The domain compiles without EF Core, ASP.NET Core, database drivers or cloud SDKs. | `Assembly.GetReferencedAssemblies()`; compiled references list only assemblies actually used. |
| `Domain_does_not_depend_on_infrastructure_or_api_types` | Dependencies point inward. | ArchUnitNET `NotDependOnAny`. |
| `Bounded_contexts_use_each_other_only_through_contracts` | A context sees another only through its `.Contracts` namespace. | ArchUnitNET, one theory case per ordered pair of contexts. |
| `Every_tenant_scoped_entity_has_a_tenant_query_filter` | Every entity with a tenant column has a query filter that mentions `TenantId` (NET-15). This proves the filter exists, not that it restricts rows: the two-tenant behavioural test in NET-15 proves that. | EF model: entities with a `TenantId` property must have a declared query filter that references it. Building the model opens no connection. |
| `Every_entity_is_tenant_scoped_or_explicitly_global` | Fails closed: a new entity without a tenant column must be added to an allow-list on purpose. | EF model plus `SolutionMap.GlobalEntities`. |
| `Every_integration_event_carries_the_tenant_id` | Consumers can scope work to a tenant. | Reflection for a public `TenantId` property. An explicit interface implementation satisfies the compiler but is not serialized by System.Text.Json, so the tenant id would never reach the consumer. |
| `Namespaces_match_assembly_names` | Code lives where its assembly says. | Reflection, skipping compiler- and source-generator-emitted types. |

When adapting the tenancy check, match the filter by its EF Core 10 name (`f.Key == "Tenant"`), so a soft-delete
filter that happens to mention `TenantId` can't satisfy it. In an inheritance hierarchy EF accepts a
filter only on the root type and throws for a derived one, and `GetDeclaredQueryFilters()` on a derived type is
empty, so check root types only (`e.BaseType is null`); derived types inherit the root's filter.

All solution-specific names live in one `SolutionMap` class at the top of the file. `CreateDbContextForModel`
must construct the context the way production does; if the context is pooled (no scoped constructor
parameters), construct it with options only and set the tenant property afterwards.

## Adding your own rules
Good candidates are invariants that have been broken once, or would be expensive to break:
- Controllers and consumers don't depend on `DbContext` (NET-19):
  `Types().That().ResideInNamespace("Shop.Api.Controllers").Should().NotDependOnAny(Types().That().AreAssignableTo(typeof(DbContext)))`.
- No public method outside the data assembly returns `IQueryable<>` (NET-11): reflection over public methods.
- Test assemblies don't reference `Microsoft.EntityFrameworkCore.InMemory` (NET-16): referenced-assembly check.
- Every `ICommandHandler<>` implementation is registered in DI: build the provider in the test and resolve each.

Each rule message should say what to do, not only what failed (`Because(...)`), so the agent or person
who breaks it can fix it without reading this file.
