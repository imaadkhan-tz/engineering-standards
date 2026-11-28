# Module design rules: full entries

Last verified: 2026-11-28. Assumes Python 3.12+, .NET 10, import-linter 2.x, ArchUnitNET 0.13.5.

## Contents
- DES-1 Every changed line traces to the request
- DES-2 Deep modules, the deletion test, no pass-through layers
- DES-3 Abstraction only at a real seam
- DES-4 Functional core, imperative shell
- DES-5 Search before writing
- DES-6 Observable behaviour is contract (Hyrum's law)
- DES-7 Chesterton's fence
- DES-8 Modular monolith with enforced boundaries
- DES-9 ADRs for one-way doors
- DES-10 Hard-code until a second value exists
- DES-11 Design it twice
- DES-12 Names state domain intent and are greppable
- DES-13 Confirm before breaking changes or new patterns
- DES-14 Follow the codebase's structure; no reflexive templates
- DES-15 Split for cohesion, not line counts
- DOC-1 Comments explain why and contracts

---

### DES-1 · MUST · Every changed line traces to the request; structural changes land separately
**Why:** Drive-by renames, reformatting and "while I was here" refactors bury the real change, break
`git blame`, and make a reviewer unable to tell whether behaviour changed. Mixing a refactor with a
feature is the most common reason a small fix becomes an unreviewable diff.

**Bad / good:**
```text
Bad:  one commit: "Add refund endpoint" touching 14 files, including a rename of
      OrderService -> OrderManager, import reordering, and a new retry helper.
Good: commit 1 "Extract refund calculation (no behaviour change)", tests green before and after;
      commit 2 "Add refund endpoint", which touches only what the endpoint needs.
      Hand-off: "Noticed OrderService duplicates pricing logic in invoices.py; not changed."
```
**Enforced by:** review; PR size guidance (DEL-1); `standards-reviewer` agent.

**Doesn't apply when:** the refactor is required to make the change possible. Then do it first, as its
own commit with no behaviour change, and say so.

**Source:** Kent Beck, *Tidy First?* (2023), https://www.oreilly.com/library/view/tidy-first/9781098151232/ ;
Google eng-practices, "Small CLs", https://google.github.io/eng-practices/review/developer/small-cls.html ;
Karpathy-derived guidelines ("Every changed line should trace directly to the user's request"), https://github.com/forrestchang/andrej-karpathy-skills/blob/main/CLAUDE.md

---

### DES-2 · SHOULD · Build deep modules; apply the deletion test; collapse pass-through layers
**Why:** A module's cost is its interface (what callers must know); its value is the behaviour it hides.
Shallow modules (wrappers that rename, layers that forward, classes that hold one method) cost as much
to learn as they save. Ousterhout: it matters more that a module has a simple interface than a simple
implementation.

**The deletion test:** imagine deleting the module and inlining it into its callers. If complexity
disappears, it was a pass-through and should go. If the same complexity reappears in every caller,
the module was earning its keep.

**Bad / good:**
```python
# Bad: three layers, one decision. Each class forwards to the next.
class UserService:
    def __init__(self, manager: UserManager) -> None: self._manager = manager
    def get_user(self, user_id: UserId) -> User: return self._manager.get_user(user_id)

class UserManager:
    def __init__(self, repo: UserRepository) -> None: self._repo = repo
    def get_user(self, user_id: UserId) -> User: return self._repo.get_user(user_id)

# Good: one module that hides something real (caching, the soft-delete rule, the query).
class Users:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, user_id: UserId) -> User:
        """Return an active user. Raises UserNotFound for missing or soft-deleted users."""
        user = self._session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise UserNotFound(user_id)
        return user
```
```csharp
// Bad: controller -> IOrderService -> IOrderManager -> IOrderRepository, each forwarding the call
// and mapping OrderDto to an identical OrderModel. Good: the endpoint calls a handler that
// owns the use case and talks to DbContext directly.
app.MapGet("/orders/{id}", async (OrderId id, GetOrder handler, CancellationToken ct) =>
    await handler.HandleAsync(id, ct) is { } order ? Results.Ok(order) : Results.NotFound());
```
**Enforced by:** review (`standards-reviewer` runs the deletion test on new classes).

**Doesn't apply when:** a thin layer exists to enforce a boundary you have chosen deliberately, such as
the public API module of a bounded context (DES-8) or an anti-corruption layer over a third-party
model. Thin is fine there because the layer hides a dependency direction, not behaviour.

**Source:** John Ousterhout, *A Philosophy of Software Design*, 2nd ed., ch. 4 "Modules Should Be Deep"
and ch. 7 "Different Layer, Different Abstraction", https://web.stanford.edu/~ouster/cgi-bin/book.php ;
Matt Pocock, `codebase-design` skill (deletion test), https://github.com/mattpocock/skills

---

### DES-3 · MUST · Add an abstraction only at a real seam
**Why:** Interface + factory + strategy for a single implementation is the signature over-engineering of
generated code. It triples the files, hides the one real code path behind indirection, and guesses the
shape of a variation that has not happened. When the second case arrives it rarely fits the guess, and
the wrong abstraction is harder to remove than duplication.

A seam is real when, today, at least one of these holds:
- it is an I/O boundary (network, database, filesystem, clock, randomness, paid API);
- a test uses a second implementation (a fake) through it;
- a second production implementation exists.

One adapter is a hypothetical seam. Two adapters make it real.

**Bad / good:**
```python
# Bad: one email sender, wrapped for a future that may never come.
class Notifier(ABC):
    @abstractmethod
    def send(self, recipient: str, message: str) -> None: ...

class EmailNotifier(Notifier): ...
class NotifierFactory:
    @staticmethod
    def create(kind: str) -> Notifier:
        if kind == "email":
            return EmailNotifier()
        raise ValueError(kind)

# Good: a function for the use case, depending on the I/O client it actually needs.
def send_password_reset(mail: MailClient, user: User, link: ResetLink) -> None:
    mail.send(to=user.email, subject="Reset your password", body=render_reset(link))
```
`MailClient` is the seam because it is I/O. Declare it as a `Protocol` only if a test passes a fake;
otherwise use the concrete client class. When SMS genuinely arrives, extract the common shape from two
real implementations.

```csharp
// Good in .NET: depend on the concrete type until a second implementation or a test fake exists.
// Registering an interface for one class "because DI" is not a reason.
builder.Services.AddScoped<PasswordResetMailer>();
```
**Enforced by:** review; `standards-reviewer` flags single-implementation interfaces added in the diff.

**Doesn't apply when:** the abstraction is the published extension point of a library or framework you
are building, where third parties are the second implementation; or the repo's convention requires an
interface per injected service and the user has not asked to change it (DES-14).

**Source:** Sandi Metz, "The Wrong Abstraction" ("duplication is far cheaper than the wrong
abstraction"), https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction ; Matt Pocock, `codebase-design`
("One adapter means a hypothetical seam. Two adapters means a real one."), https://github.com/mattpocock/skills ;
Michael Feathers, *Working Effectively with Legacy Code*, ch. 4 "The Seam Model".

---

### DES-4 · SHOULD · Keep decisions in a functional core and I/O in a thin imperative shell
**Why:** When business rules are interleaved with database calls and HTTP requests, every test needs a
mock, every rule is hard to see, and the same rule gets reimplemented in the batch job. Pure functions
over values are trivially testable with real inputs, and the shell becomes so thin it needs only a few
integration tests.

**Bad / good:**
```python
# Bad: the pricing rule is buried in I/O and can only be tested with mocks.
async def checkout(cart_id: CartId) -> None:
    cart = await repo.load(cart_id)
    total = Decimal(0)
    for line in cart.lines:
        product = await catalog.get(line.sku)           # I/O inside the rule
        if product.on_sale and await flags.enabled("sale"):
            total += product.sale_price * line.qty
        ...

# Good: the shell gathers inputs, the core decides, the shell acts.
def price_cart(lines: Sequence[CartLine], products: Mapping[Sku, Product], sale_on: bool) -> Money:
    ...  # pure: no I/O, no clock, no globals

async def checkout(cart_id: CartId) -> None:
    cart = await repo.load(cart_id)
    products = await catalog.get_many(line.sku for line in cart.lines)
    total = price_cart(cart.lines, products, sale_on=await flags.enabled("sale"))
    await repo.save_total(cart_id, total)
```
**Enforced by:** review; tests of the core need no mocks (TST-2).

**Doesn't apply when:** the code is mostly I/O orchestration with no real decisions (a proxy, a CRUD
handler). Then there is no core to extract and the shell is the whole thing.

**Source:** Gary Bernhardt, "Boundaries" (2012), https://www.destroyallsoftware.com/talks/boundaries ;
Brandon Rhodes, "The Clean Architecture in Python" (PyOhio 2014), https://rhodesmill.org/brandon/talks/#clean-architecture-python

---

### DES-5 · MUST · Search before writing new code
**Why:** Agents write a new retry loop, date parser or `chunk()` helper instead of finding the one
already in the repo or the standard library. GitClear's 2025 analysis reports 4x more code cloning and
copy/pasted lines exceeding moved lines for the first time. Each duplicate is a second place to fix the
next bug.

**Bad / good:**
```text
Bad:  writes utils/retry.py with a hand-rolled backoff loop.
Good: git grep -n -i "retry\|backoff" ; finds the project's existing tenacity policy in
      clients/http.py ; reuses it. Hand-off notes the search and the result.
```
Search order: the repo (`git grep`, symbol search), the standard library (`itertools.batched` in 3.12,
`pathlib`, `zoneinfo`), installed dependencies (`uv pip list`, `dotnet list package`), then a new
dependency (DEP-1).

**Enforced by:** review; the hand-off lists the searches run when a new helper is added.

**Doesn't apply when:** the existing helper is wrong for the case and changing it would break its
callers. Then write the new one and say why the old one did not fit.

**Source:** GitClear, "AI Copilot Code Quality: 2025", https://www.gitclear.com/ai_assistant_code_quality_2025_research ;
Geoffrey Huntley ("search before creating"), https://ghuntley.com/ralph/

---

### DES-6 · MUST · Treat every observable behaviour of a public interface as a contract
**Why:** Callers depend on what the code does, not on what the docstring promises: result ordering,
exception types, error text, default values, timing, the shape of `None` vs empty list. "Harmless"
changes to any of these break someone. Hyrum's law: with enough users, all observable behaviours will
be depended on by somebody.

**Bad / good:**
```python
# Bad: "cleanup" that silently changes three behaviours of a shared function.
def list_invoices(customer_id: CustomerId) -> list[Invoice]:
    return sorted(repo.invoices(customer_id), key=lambda i: i.total)  # was: by issued_at
    # also now raises InvoiceError instead of LookupError, and returns [] instead of None

# Good: keep the behaviour, or change it as a stated, agreed step (DES-13) with every caller updated.
```
To shrink what callers can come to rely on: return the narrowest type (`Sequence`, not `list`, if order
is not promised), document unordered results as unordered, and keep internal ids and error text out of
public payloads.

**Enforced by:** review; `oasdiff` for HTTP contracts (API-1); public API snapshot tests for libraries
(for example `PublicApiGenerator` in .NET).

**Doesn't apply when:** the code is private to one module and every caller is in the diff.

**Source:** Hyrum's Law, https://www.hyrumslaw.com/ ; *Software Engineering at Google*, ch. 1,
https://abseil.io/resources/swe-book/html/ch01.html

---

### DES-7 · MUST · Do not remove code whose purpose you cannot explain
**Why:** Code that looks dead is often reached by reflection, DI registration, a config value, a
template, a cron entry, another repository or an external client. Agents delete it because static
references show nothing, and the failure appears in production days later. Chesterton's fence: if you
do not see the use of it, find out before you clear it away.

**Bad / good:**
```bash
# Good: before deleting `legacy_tax_rounding`, look for every way it could be reached.
git grep -n "legacy_tax_rounding"            # code, config, templates, SQL, YAML
git log -S "legacy_tax_rounding" --oneline   # why it was added
git log -L :legacy_tax_rounding:app/tax.py   # how it changed
```
Then either explain its purpose in the hand-off and delete it as a separate commit, or leave it and
mention it. Delete without asking only code your own change made unused.

**Enforced by:** review; `vulture` or `deptry` findings are leads to investigate, not deletion lists.

**Doesn't apply when:** the code was added in the same branch, or tests and a usage search together show
it is unreachable and the user asked for the cleanup.

**Source:** G. K. Chesterton, *The Thing* (1929), "The Drift from Domesticity" (via verification table);
grugbrain.dev on Chesterton's fence, https://grugbrain.dev/

---

### DES-8 · SHOULD · Start with a modular monolith whose boundaries are enforced by tests
**Why:** Microservices for a small team buy network failure modes, distributed transactions and a deploy
pipeline per service before the domain boundaries are known. A monolith without enforced boundaries
decays into a ball of mud just as surely. The middle path is one deployable with modules that own their
data and talk through public interfaces, with the rules checked in CI. Write invariants such as "every
tenant-owned table is filtered by tenant" as tests too: prose rules are forgotten, failing tests are not.

**Bad / good:**
```toml
# Good: pyproject.toml. Module internals live in underscore packages; outsiders use the public API.
[tool.importlinter]
root_package = "shop"
include_external_packages = true

[[tool.importlinter.contracts]]
name = "Module internals are private"
type = "private_modules"

[[tool.importlinter.contracts]]
name = "Domain code does not import frameworks"
type = "forbidden"
source_modules = ["shop.billing._domain", "shop.orders._domain"]
forbidden_modules = ["fastapi", "sqlalchemy", "httpx"]
```
```csharp
// Good: ArchUnitNET test in .NET. Project references block the obvious cases at compile time;
// the test catches the rest (namespaces inside one project, transitive leaks).
[Fact]
public void Billing_does_not_depend_on_ordering_internals() =>
    Types().That().ResideInNamespaceOrBelow("Shop.Billing").Should()
        .NotDependOnAny(Types().That().ResideInNamespaceOrBelow("Shop.Ordering.Internal"))
        .Check(Architecture);
```
More examples, including a pytest check that every tenant-owned model has a tenant column, are in
[seams-and-boundaries.md](seams-and-boundaries.md).

**Enforced by:** `lint-imports` (import-linter) in CI; ArchUnitNET or NetArchTest tests; project
references; per-module database schemas.

**Doesn't apply when:** independent scaling, deployment cadence or team ownership is a requirement now,
and you have the operational maturity (CI/CD, observability, on-call) to run distributed services. Then
each service owns its data; a shared database between services is a distributed monolith.

**Source:** Martin Fowler, "MonolithFirst", https://martinfowler.com/bliki/MonolithFirst.html ;
"Microservice Prerequisites", https://martinfowler.com/bliki/MicroservicePrerequisites.html ;
import-linter docs, https://import-linter.readthedocs.io/ ; ArchUnitNET, https://github.com/TNG/ArchUnitNET

---

### DES-9 · SHOULD · Record one-way-door decisions in an ADR; scale design effort with irreversibility
**Why:** Hard-to-reverse choices (a datastore, a public contract, a module boundary, a framework, an
event schema) get made in a chat and forgotten. Six months later nobody knows why, so the decision is
either relitigated or cargo-culted. Reversible choices, by contrast, deserve speed, not ceremony.

**Bad / good:**
```text
Bad:  "Switched job processing to Kafka" buried in a PR description.
Good: docs/adr/0007-use-postgres-queue-for-jobs.md with Context, Decision, Consequences (including
      the negative ones), Status, and the alternative that was rejected and why.
```
Use `/standards:adr` to draft one; the template is in [design-it-twice.md](design-it-twice.md). ADRs are
immutable once accepted: supersede with a new ADR instead of editing.

**Enforced by:** review; `/standards:adr`.

**Doesn't apply when:** the decision is a two-way door (internal, cheap to undo). A sentence in the PR
description is enough.

**Source:** Michael Nygard, "Documenting Architecture Decisions" (2011),
https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions ; Jeff Bezos, 2015 letter to
shareholders (Type 1 "one-way door" vs Type 2 decisions), https://www.sec.gov/Archives/edgar/data/1018724/000119312516530910/d168744dex991.htm

---

### DES-10 · MUST · Hard-code until a second value exists
**Why:** Options nobody sets are speculative generality: each flag doubles the paths to test, each
setting is a new production failure mode (missing, mistyped, different per environment), and each
keyword argument becomes a contract (DES-6). Agents add them to look thorough.

**Bad / good:**
```python
# Bad
def export_report(
    rows: Iterable[Row],
    fmt: str = "csv",                 # only csv is ever used
    delimiter: str = ",",
    encoding: str = os.getenv("REPORT_ENCODING", "utf-8"),
    on_error: Callable[[Exception], None] | None = None,
) -> bytes: ...

# Good
def export_report_csv(rows: Iterable[Row]) -> bytes: ...
```
**Enforced by:** review; ruff `FBT001` (boolean positional parameters) catches the most common
mode-switch flag; ruff `ARG001` catches parameters no code reads.

**Doesn't apply when:** the value genuinely differs today between environments or tenants (a URL, a
credential, a limit agreed per customer), or the user asked for the option.

**Source:** Martin Fowler, *Refactoring*, 2nd ed., "Speculative Generality" smell,
https://martinfowler.com/books/refactoring.html ; Karpathy-derived guidelines ("No 'flexibility' or
'configurability' that wasn't requested"), https://github.com/forrestchang/andrej-karpathy-skills/blob/main/CLAUDE.md

---

### DES-11 · SHOULD · Design it twice before building a non-trivial module or interface
**Why:** The first design that comes to mind is rarely the best, and an agent's first design is the
statistically common one, not the one that fits this codebase. Sketching a second, genuinely different
design takes minutes and either confirms the first or exposes its weakness before code exists.

**Bad / good:**
```text
Bad:  one design, presented as the answer.
Good: A. Per-channel classes behind a Notifier protocol. Interface: send(recipient, message).
      B. One send_notification(user, template) function that reads the user's channel preference.
      B wins today: one channel exists, preferences live on the user, and B's interface is smaller.
      Revisit when a second channel is in scope.
```
Procedure and comparison criteria are in [design-it-twice.md](design-it-twice.md).

**Enforced by:** review; `/standards:design`.

**Doesn't apply when:** the change is a two-way door inside one module, or follows an existing pattern
exactly.

**Source:** Ousterhout, *A Philosophy of Software Design*, ch. 11 "Design it Twice",
https://web.stanford.edu/~ouster/cgi-bin/book.php

---

### DES-12 · SHOULD · Name things for domain intent, specifically enough to grep
**Why:** `data`, `result`, `process()`, `handle()`, `Manager`, `Helper` and `utils.py` say nothing about
the domain, collide across the codebase, and make search useless. A name that cannot be grepped
uniquely forces every reader to trace types by hand. Names assembled at runtime (`getattr(self,
f"handle_{kind}")`) are invisible to search and to "find references".

**Bad / good:**
```python
# Bad
def process(data: dict) -> dict: ...
class OrderManager: ...
handler = getattr(self, f"on_{event.type}")

# Good
def apply_late_fee(invoice: Invoice, as_of: date) -> Invoice: ...
class OrderFulfilment: ...
HANDLERS: Mapping[EventType, Handler] = {EventType.PAYMENT_SETTLED: on_payment_settled}
```
Use the words the domain experts use (ubiquitous language), the same word for the same concept
everywhere, and units in names where the type does not carry them (`timeout_seconds`).

**Enforced by:** review; ruff `N` (pep8-naming) covers casing only.

**Doesn't apply when:** a short name has tiny scope (`i` in a three-line loop, `db` in a fixture) or the
generic name is the established term (`Request` in a web framework).

**Source:** Eric Evans, *Domain-Driven Design* (2003), "Ubiquitous Language"; Google eng-practices,
"What to look for in a code review: Naming", https://google.github.io/eng-practices/review/reviewer/looking-for.html

---

### DES-13 · MUST · Confirm before a breaking change to a shared contract or before introducing a new pattern
**Why:** An agent that changes a function signature used in forty places, alters an event payload, or
introduces a repository-plus-unit-of-work pattern into a codebase that had none has made a team-wide
decision alone. Requiring a short, explicit statement of risk and justification first stops most
over-engineering and most accidental breakage at the cheapest moment.

**Bad / good:**
```text
Bad:  silently changes `get_user(id)` to `get_user(id, include_deleted=False)` and updates the callers it found.
Good: "This changes a shared contract. `get_user` is called from 41 sites in 3 packages and by the
       admin service over HTTP. Proposal: add `get_user_including_deleted()` instead, which breaks
       nothing. Alternatively change the signature and update all callers in one commit. Which do you prefer?"
```
Applies to: public function and class signatures, shared utilities, HTTP or gRPC contracts, database
schemas, event and message payloads, configuration keys, and any design pattern, library or layer the
codebase does not already use. The message template is in [design-it-twice.md](design-it-twice.md).

**Enforced by:** review; `spec-reviewer` agent flags unrequested contract changes.

**Doesn't apply when:** the user already asked for exactly that change, or every caller is private and
inside the diff. In unattended runs, choose the non-breaking option and say which.

**Source:** Hyrum's Law, https://www.hyrumslaw.com/ ;
Google AIP-180 "Backwards compatibility", https://google.aip.dev/180

---

### DES-14 · SHOULD · Follow the structure the codebase already uses; never impose a template
**Why:** Agents reach for the most-published architecture, not the one the problem needs: four projects
(`Domain`, `Application`, `Infrastructure`, `Api`), a mediator, a mapper and a repository per entity for
a CRUD service. The result is several files and two libraries per endpoint, and a codebase where half
the features use the new pattern and half do not.

**Bad / good:**
```csharp
// Bad (new .NET service, reflexive template): controller -> IMediator.Send(command) -> pipeline
// behaviours -> handler -> IRepository<T> -> DbContext, with AutoMapper profiles at each hop.

// Good: a vertical slice. One file per use case; the handler is explicit and greppable.
public sealed class PlaceOrder(ShopDb db, TimeProvider clock)
{
    public async Task<OrderId> HandleAsync(PlaceOrderRequest req, CancellationToken ct)
    {
        var order = Order.Place(req.CustomerId, req.Lines, clock.GetUtcNow());
        db.Orders.Add(order);
        await db.SaveChangesAsync(ct);
        return order.Id;
    }
}
// Program.cs: builder.Services.AddScoped<PlaceOrder>();
// Endpoint:   app.MapPost("/orders", (PlaceOrderRequest r, PlaceOrder h, CancellationToken ct) => h.HandleAsync(r, ct));
```
Explicit handler classes registered in `Program.cs` are easy for people and agents to follow and grep.
A mediator is acceptable where a codebase already standardised on one; since July 2025 MediatR (v13+)
and AutoMapper (v15+) are dual-licensed with a commercial licence for larger organisations, which is a
further reason not to add them by default. Map by hand or with a source-generated mapper when a mapping
is real.

In Python the same applies: follow the existing package layout; prefer one module per feature with
plain functions and classes over parallel `services/`, `managers/`, `repositories/` trees.

**Enforced by:** review; DES-13 (a new pattern needs agreement).

**Doesn't apply when:** the repo already uses the template consistently. Then follow it (consistency
wins) and raise the cost separately if it hurts.

**Source:** Jimmy Bogard, "Vertical Slice Architecture", https://www.jimmybogard.com/vertical-slice-architecture/ ;
Jimmy Bogard, "AutoMapper and MediatR Commercial Editions Launch Today" (2 Jul 2025),
https://www.jimmybogard.com/automapper-and-mediatr-commercial-editions-launch-today/ ; Google Python
Style Guide, "Parting Words" (be consistent), https://google.github.io/styleguide/pyguide.html

---

### DES-15 · SHOULD · Split code for cohesion, not for line counts
**Why:** "Functions should be small" applied mechanically produces chains of three-line private methods
that must be read in order, each with a name that hides nothing (`_prepare`, `_process`, `_finalise`).
Ousterhout's critique of Clean Code is exactly this: depth and cohesion matter more than length. Size
limits are useful as prompts to look, and harmful as gates.

**Bad / good:**
```python
# Bad: a cohesive 25-line algorithm split into five helpers used once each, passing six
# variables between them. The reader now jumps between five places to follow one idea.

# Good: one function that reads top to bottom, with a helper only where a piece has its own name
# and reason to exist (it is reused, independently testable, or hides a real detail).
def allocate_stock(order: Order, warehouses: Sequence[Warehouse]) -> Allocation: ...
```
Sandi Metz's rules (classes up to 100 lines, methods up to 5 lines, at most 4 parameters, one object
per controller action) come from a 2013 thoughtbot post and carry "rule zero": break them if you have a
good reason or your pair agrees. Treat them as that: a signal to look again, never a reason to split.
The full position is in [deep-modules.md](deep-modules.md).

**Enforced by:** ruff `C901`, `PLR0912`, `PLR0913`, `PLR0915` as review prompts with thresholds set per
repo; review.

**Doesn't apply when:** a function mixes levels of abstraction or several responsibilities. Then split
it, along the responsibility lines.

**Source:** John Ousterhout and Robert Martin, "A Philosophy of Software Design vs Clean Code",
https://github.com/johnousterhout/aposd-vs-clean-code ; Caleb Hearth, "Sandi Metz' Rules For Developers"
(thoughtbot, 2013), https://thoughtbot.com/blog/sandi-metz-rules-for-developers

---

### DOC-1 · MUST · Comments explain why and state contracts; never narrate or record history
**Why:** Generated code is full of comments that restate the next line (`# Loop through users`),
docstrings that repeat the signature, "Step 1" banners, and changelog notes (`# Updated to use the new
client`). They double the reading, go stale, and drown the few comments that matter: why this odd
choice was made, what the caller must guarantee, what the function promises.

**Bad / good:**
```python
# Bad
# Get the user
user = users.get(user_id)
# Added retry for ticket PAY-123
for attempt in range(3): ...

def charge(amount: Money, customer: Customer) -> Charge:
    """Charge the customer the amount.

    Args:
        amount: The amount.
        customer: The customer.
    """

# Good: interface comment states the contract; implementation comment explains the non-obvious.
def charge(amount: Money, customer: Customer) -> Charge:
    """Charge `customer`, at most once per `amount.idempotency_key`.

    Raises PaymentDeclined (not retryable) or ProviderUnavailable (retryable). On ProviderUnavailable
    the charge may still have succeeded; reconcile before retrying with a new key.
    """
    # The provider rounds half-even on its side; round here the same way or totals drift by a cent.
    cents = amount.to_minor_units(rounding=ROUND_HALF_EVEN)
```
History belongs in commit messages, ticket links in the PR, commented-out code nowhere.

**Enforced by:** ruff `ERA001` (commented-out code); ruff `TD002`/`TD003` (TODOs need an author and a
link); `scan_diff` hook flags changelog-style comments; .NET `CS1591` with `GenerateDocumentationFile`
for public library APIs.

**Doesn't apply when:** a short "what" comment summarises a dense block that cannot be made clearer
(a bit-twiddling expression, a regular expression). Then say what it matches, and why.

**Source:** Ousterhout, *A Philosophy of Software Design*, ch. 13 "Comments Should Describe Things that
Aren't Obvious from the Code"; Google Python Style Guide §3.8 "Comments and Docstrings",
https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings
