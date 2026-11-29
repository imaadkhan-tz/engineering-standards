# Seams and boundaries

Last verified: 2026-11-29. Assumes Python 3.12+, import-linter 2.x (contract types checked against the
v2.17 docs), .NET 10, ArchUnitNET 0.13.5.

## Contents
- Real vs hypothetical seams
- Where the seams go in a backend service
- Python: Protocols at the edge, concrete everywhere else
- Functional core, imperative shell in practice
- Modular monolith: what "enforced" means
- import-linter contracts
- Architecture tests for isolation invariants (Python)
- .NET: boundaries without a template
- When to split into services

---

## Real vs hypothetical seams

A seam is a place where you can change behaviour without editing the caller. Every seam costs an
interface, a registration, and a hop for every reader. A seam is **real** when something uses it today:

| Situation | Seam? | What to do |
|---|---|---|
| Network, database, filesystem, clock, randomness, paid API | Real (I/O) | One client class per external system, owned by you. |
| A test passes a fake through it | Real (test) | A `Protocol` (Python) or interface (.NET) with the real client and the fake. |
| Two production implementations exist now | Real | Abstract over what the two actually share. |
| "We might support SMS later" | Hypothetical | Concrete code now. Extract when the second arrives. |
| "Interfaces make DI work" | Hypothetical | DI containers resolve concrete types. Register the class. |
| "So we can swap the database" | Hypothetical | You will not swap it without rewriting queries anyway. Own a repository only if it hides something (DES-2). |

One adapter is a hypothetical seam; two adapters make it real. A fake that tests actually use counts as
the second adapter. A fake written "in case" does not.

When the second implementation arrives, design the abstraction from both concrete cases. The shape you
would have guessed from one is usually wrong in the parameter list, the error model, or the sync/async
split.

## Where the seams go in a backend service

The seams that are almost always real:
- **Outbound clients** to other services and vendors (HTTP, gRPC, queues, email, object storage).
- **Persistence**, at the level of use-case queries, not a generic `IRepository<T>`.
- **Time and randomness** (`TimeProvider` in .NET; an injected `Clock` or `now: Callable[[], datetime]`
  in Python) so tests are deterministic.
- **The process edge**: the HTTP handler, the queue consumer, the CLI. These are where input is parsed
  (ERR-5) and where the imperative shell lives.

Seams that are usually hypothetical: interfaces between your own domain classes, a strategy for a rule
with one variant, a plugin registry with one plugin, an event bus inside one process with one subscriber.

## Python: Protocols at the edge, concrete everywhere else

```python
# ports.py: only for I/O that tests replace.
class PaymentGateway(Protocol):
    async def charge(self, amount: Money, source: PaymentSource, *, idempotency_key: str) -> ChargeResult: ...

# app factory: build concrete clients once and inject them.
def create_app(settings: Settings) -> FastAPI:
    gateway = StripeGateway(api_key=settings.stripe_key, timeout=httpx.Timeout(5.0, connect=2.0))
    app = FastAPI()
    app.state.gateway = gateway  # tests build the app with a FakeGateway instead
    ...

# handlers are plain classes or functions that take their dependencies explicitly.
class CapturePayment:
    def __init__(self, gateway: PaymentGateway, payments: Payments) -> None: ...
    async def handle(self, cmd: CapturePaymentCommand) -> PaymentId: ...
```

`Protocol` is structural, so the real client needs no inheritance and the fake is a plain class. Prefer it
to `ABC` for seams. Use `ABC` only for a base class that carries shared implementation.

## Functional core, imperative shell in practice

The shape of most use cases:

```python
async def renew_subscription(sub_id: SubscriptionId, deps: Deps) -> None:
    # Shell: gather everything the decision needs.
    sub = await deps.subscriptions.get(sub_id)
    usage = await deps.usage.for_period(sub_id, sub.current_period)
    now = deps.clock.now()

    # Core: a pure function returning a decision as data.
    decision = decide_renewal(sub, usage, now)

    # Shell: carry the decision out.
    match decision:
        case Renew(invoice=invoice):
            await deps.billing.issue(invoice)
        case Suspend(reason=reason):
            await deps.subscriptions.suspend(sub_id, reason)
        case NoAction():
            pass
```

`decide_renewal` is tested exhaustively with plain values and property tests (TST-6), no mocks. The shell
gets a few integration tests against real infrastructure (TST-4). Returning the decision as data (a small
closed set of types checked with `match` and `assert_never`) keeps the core free of side effects.

Where this does not fit: thin CRUD handlers and proxies with no real decision. Do not invent a core.

## Modular monolith: what "enforced" means

A modular monolith is one deployable split into modules that:
1. **Own their data.** Each module has its own tables (ideally its own schema). No module queries another
   module's tables; it calls that module's public API.
2. **Expose a small public API.** A `api.py` (Python) or a public set of types (.NET); everything else is
   internal.
3. **Have their dependency rules checked in CI.** Not in a wiki. A boundary that is not tested has already
   been crossed somewhere.

Cross-module references to data are ids or URIs, never foreign keys into another module's tables and
never cross-module joins. That is what makes a later extraction into a service possible.

## import-linter contracts

`lint-imports` reads contracts from `pyproject.toml` (or `.importlinter`) and fails when the import graph
breaks them. Current contract types: `forbidden`, `layers`, `independence`, `private_modules`,
`acyclic_siblings`, plus custom contracts.

```toml
[tool.importlinter]
root_package = "shop"
include_external_packages = true   # required to forbid third-party packages

# Modules keep internals in underscore packages: shop/billing/_internal/...
# Only direct imports are checked by this contract type.
[[tool.importlinter.contracts]]
name = "Module internals are private"
type = "private_modules"

# Inside each module: api -> service -> domain, never upwards.
[[tool.importlinter.contracts]]
name = "Layering inside modules"
type = "layers"
containers = ["shop.billing", "shop.orders", "shop.catalog"]
layers = ["api", "_service", "_domain"]

# The domain stays free of frameworks and I/O libraries.
[[tool.importlinter.contracts]]
name = "Domain is framework-free"
type = "forbidden"
source_modules = ["shop.billing._domain", "shop.orders._domain", "shop.catalog._domain"]
forbidden_modules = ["fastapi", "sqlalchemy", "httpx"]
```

Run `lint-imports` in the same `make check` CI runs. When a contract needs an exception, use
`ignore_imports` with a comment saying why, and treat each entry as debt.

## Architecture tests for isolation invariants (Python)

import-linter covers imports. Invariants about the model need a test. Multi-tenant data is the usual case:
a single query without a tenant filter is a cross-tenant data leak.

```python
# tests/architecture/test_tenancy.py
from shop.db import Base

GLOBAL_TABLES = {"currencies", "countries"}  # reference data with no tenant, reviewed explicitly


def test_every_table_is_tenant_scoped() -> None:
    missing = [
        table.name
        for table in Base.metadata.sorted_tables
        if table.name not in GLOBAL_TABLES and "tenant_id" not in table.columns
    ]
    assert missing == [], f"tables without tenant_id: {missing}"
```
<!-- snippet: des-8-tenant-events-walk -->
```python
import importlib
import pkgutil


def all_subclasses(cls: type) -> set[type]:
    """Every subclass at any depth; __subclasses__() returns direct children only."""
    found: set[type] = set()
    for sub in cls.__subclasses__():
        found |= {sub} | all_subclasses(sub)
    return found


def test_every_integration_event_carries_tenant() -> None:
    import shop.events
    from shop.events import IntegrationEvent

    # A class exists for __subclasses__() only once its module is imported, so import the whole package.
    for mod in pkgutil.walk_packages(shop.events.__path__, prefix="shop.events."):
        importlib.import_module(mod.name)
    events = all_subclasses(IntegrationEvent)
    assert events, "no IntegrationEvent subclasses found; the test would pass vacuously"
    offenders = sorted(cls.__qualname__ for cls in events if "tenant_id" not in cls.model_fields)
    assert offenders == [], f"events without tenant_id: {offenders}"
```

Pair the schema test with a runtime guard where the ORM allows it (a session-level filter or a
repository base that requires a tenant) and with negative tests that one tenant cannot read another's
rows (SEC-1). The architecture test catches the new table someone forgets; the negative test catches the
query that bypasses the filter.

## .NET: boundaries without a template

Defaults for a new .NET 10 service:
- **Start with one project** (plus a test project) and folders per feature. Add projects when there is a
  boundary to enforce, not to mirror a diagram.
- **Vertical slices are fine.** One file per use case holding the request type, the handler and the
  endpoint mapping. Explicit handler classes registered in `Program.cs` are greppable and need no library.
- **No reflexive Clean Architecture template.** A four-project split (`Domain`, `Application`,
  `Infrastructure`, `Api`) with a mediator, pipeline behaviours, AutoMapper profiles and
  `IRepository<T>` is a lot of structure for a CRUD service. Use it when the codebase already does.
- **`DbContext` is already a unit of work and its `DbSet`s are repositories.** Wrap them only when the
  wrapper hides a real query policy (tenant filters, soft delete), and prefer EF Core global query filters
  for those.
- **Enforce module boundaries** with project references where modules are separate projects (the
  compiler blocks the edge), and with architecture tests for rules inside a project.

```csharp
// tests/Architecture/ModuleBoundaryTests.cs (ArchUnitNET, xUnit: TngTech.ArchUnitNET.xUnit)
public class ModuleBoundaryTests
{
    private static readonly Architecture Architecture =
        new ArchLoader().LoadAssemblies(typeof(Program).Assembly).Build();

    private static readonly IObjectProvider<IType> BillingInternals =
        Types().That().ResideInNamespaceOrBelow("Shop.Billing.Internal").As("Billing internals");

    [Fact]
    public void Only_billing_uses_billing_internals() =>
        Types().That().DoNotResideInNamespaceOrBelow("Shop.Billing").Should()
            .NotDependOnAny(BillingInternals).Check(Architecture);

    [Fact]
    public void Domain_does_not_reference_infrastructure() =>
        Types().That().ResideInNamespaceOrBelow("Shop.Domain").Should()
            .NotDependOnAny(Types().That().ResideInNamespaceOrBelow("Shop.Infrastructure"))
            .Check(Architecture);
}
```

Keep third-party packages out of the domain with project boundaries where you can: a `Shop.Domain`
project that does not reference the EF Core package cannot use it, and the compiler is a stronger check
than any test.

A trap that makes boundary tests pass vacuously: in ArchUnitNET `ResideInNamespace("Shop.Billing")`
matches that exact namespace only, not `Shop.Billing.Invoices`. Use `ResideInNamespaceOrBelow`
(added in 0.13.5) or a `...Matching` regex, and add one deliberately violating type in a scratch run
to see the test fail before trusting it.

Encode the tenancy invariant the same way: a test that walks `DbContext.Model.GetEntityTypes()` and
asserts every tenant-owned entity has a query filter, and a test that every integration event type has a
`TenantId` property.

NetArchTest (`NetArchTest.Rules`) offers a similar fluent API; its last release was in 2021, so prefer
ArchUnitNET for new work unless the repo already uses NetArchTest.

## When to split into services

Split a module out only when at least one of these is true now, not projected:
- it must scale or deploy on a different cadence from the rest;
- a separate team owns it and coordination cost through one deployable is the bottleneck;
- it has different reliability, security or compliance requirements that the shared process cannot meet.

And only when the prerequisites exist: automated deployment, observability across services, on-call for
the new service. The extracted service takes its tables with it. Two services sharing a database are one
system with a network in the middle.
