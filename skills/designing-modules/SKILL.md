---
name: designing-modules
description: Use when creating or reshaping modules, classes, interfaces, base classes, layers, services or packages, when adding an abstraction, factory, strategy, plugin point, configuration option or shared helper, when deleting code that looks unused, when naming things or writing comments, and when refactoring structure or reviewing a design.
---

# Designing modules

Design is the work of deciding where complexity lives. A good module hides a lot behind a small
interface, so callers learn little and change rarely. Generated code drifts the other way: an
interface, a factory and three files for one email sender, a service that forwards to a manager
that forwards to a repository, a config flag nobody sets. Each piece looks professional and each
one adds something a reader must hold in their head while hiding nothing. The target is the
smallest structure that fully solves today's problem, with seams only where the system already
varies: at I/O, at a test boundary, or where a second implementation exists now.

## When to use
- Adding a module, class, protocol/interface, base class, layer, package or project.
- Introducing a pattern (factory, strategy, mediator, repository, plugin registry, event bus).
- Adding a parameter, flag, environment variable or setting "for flexibility".
- Writing a helper that might already exist, or deleting code that looks dead.
- Changing a public function, shared utility, event or anything other code depends on.
- Choosing module boundaries or architecture for a service; writing an ADR.

## When not to use
- HTTP endpoint shape, status codes, error bodies or versioning: open `designing-apis`.
- Table, index or migration design: open `evolving-schemas`.
- A one-file script or spike that will be thrown away. Say it is throwaway, then keep it simple.

## Process
1. **Read before designing.** Read the code you will touch, its callers, its tests and two
   neighbouring modules. Search the repo, the standard library and existing dependencies for
   something that already does the job (DES-5). Done when you can name the existing pattern you
   will follow, or say in one line why none fits.
2. **Size the decision.** Classify the change as a two-way door (cheap to undo: internal function,
   private module) or a one-way door (public contract, schema, event, new pattern, cross-module
   dependency, new technology). Done when the class is stated. One-way doors go to steps 3 and 4;
   two-way doors skip to step 5.
3. **Design it twice.** For a one-way door or any new module boundary, sketch two genuinely
   different designs (different interface, not different names) and compare them on interface
   size, what each hides, and what changes when requirements move. Done when you can say why the
   loser lost. See [design-it-twice.md](references/design-it-twice.md).
4. **Confirm before committing to it.** Before a breaking change to any signature, schema, event or
   shared utility, or before introducing a pattern the codebase does not already use, tell the user
   the risk, who is affected and why the pattern earns its place, and wait for agreement (DES-13).
   Record hard-to-reverse choices in an ADR (DES-9). Done when the user has agreed, or the change
   has been reshaped so it is neither breaking nor new.
5. **Write the simplest version.** Concrete functions and classes first. Add an abstraction only at
   a real seam (DES-3); hard-code values that have one value today (DES-10); keep logic pure and
   push I/O to the edge (DES-4). Done when every type, parameter and file in the diff has a current
   caller or a current second implementation.
6. **Run the deletion test on what you added.** For each new class, layer or wrapper, imagine
   inlining it into its callers. Done when every survivor hides something its callers would
   otherwise have to know (DES-2), and pass-throughs are gone.
7. **Lock boundaries in with tests, not prose.** If the change creates or relies on a module
   boundary or an isolation invariant (tenant filter, no infrastructure in the domain), encode it in
   import-linter or an architecture test (DES-8). Done when breaking the boundary fails CI.

## Rules
Ordered by impact. Full entries, with examples and exceptions, are in [references/rules.md](references/rules.md).

- DES-3: Add an abstraction only at a real seam: I/O, a test seam in use, or a second implementation that exists today. One adapter is a hypothetical seam; two is a real one.
- DES-2: Build deep modules: a small interface over substantial behaviour. Apply the deletion test and collapse pass-through layers.
- DES-10: Hard-code until a second value exists. No options, flags, settings or hooks without a current user.
- DES-5: Search the repo, standard library and existing dependencies before writing new code; reuse or extend.
- DES-13: Confirm before a breaking change to a shared contract or before introducing a pattern the codebase does not use.
- DES-6: Treat every observable behaviour of a public interface as a contract (Hyrum's law).
- DES-7: Do not remove code whose purpose you cannot explain; check blame, history and every kind of usage first (Chesterton's fence).
- DES-1: Every changed line traces to the request; structural changes land separately from behaviour changes.
- DES-4: Keep decisions in a functional core and I/O in a thin imperative shell.
- DES-8: Start with a modular monolith whose boundaries and isolation invariants are enforced by tests; a service owns its data.
- DES-14: Follow the structure the codebase already uses; never impose a template. In .NET, vertical slices and explicit handlers are fine and MediatR or AutoMapper are not defaults.
- DES-11: Design it twice before building any non-trivial module or interface.
- DES-9: Record one-way-door decisions in an ADR; scale design effort with irreversibility.
- DES-12: Name things for domain intent, specifically enough to grep.
- DES-15: Split code for cohesion, not for line counts; size rules are review prompts, not gates.
- DOC-1: Comments explain why and state contracts; never narrate what the code does or record its history.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "An interface makes it testable." | Only if a test uses a second implementation. One concrete class with one caller is tested directly. Where a fake is needed, the seam is the I/O client, not every class. |
| "We'll need SMS and push later." | Then add the abstraction when the second channel arrives, shaped by two real examples. Guessed abstractions are the wrong ones, and Metz's point is that duplication is cheaper than the wrong abstraction. |
| "It's more extensible this way." | Extensible along an axis nobody has asked for, and rigid along the one that will actually change. Unused flexibility is code to read, test and keep compatible. |
| "Clean Architecture says to separate these layers." | A layer earns its place by hiding a decision. A layer that maps a DTO to an identical DTO and forwards the call hides nothing. |
| "Small functions are more readable." | Ten three-line functions that must be read in sequence are harder to follow than one cohesive thirty-line function. Split where a piece has a name and a reason to exist alone. |
| "This code looks unused, so I'll clean it up." | Reflection, DI registration, config, templates, other repos and external clients do not show up in an IDE's find-references. Mention it; delete only what your change orphaned. |
| "It's only an error message / ordering / default." | Someone depends on it. Changing an observable behaviour of a public interface is a breaking change until shown otherwise. |
| "Let me make it configurable just in case." | A setting with one value in every environment is a constant with extra failure modes. |
| "I'll add a `utils.py` for these helpers." | A grab-bag module has no reason to exist and no owner. Put each helper next to the code that needs it, or in a module named for what it does. |

## Red flags
- A new `ABC`, `Protocol` or `I*` interface with exactly one implementation and no fake in the tests.
- `*Factory`, `*Strategy`, `*Provider`, `*Manager`, `*Handler` base classes, or a registry, introduced in the same diff as their only concrete member.
- A method whose body is a single call to another object with the same arguments.
- New parameters with defaults that no caller overrides; new env vars or settings with one value everywhere.
- New files named `utils.py`, `helpers.py`, `common.py`, `base.py`, `Helpers.cs`, `Extensions.cs` holding unrelated functions.
- A new helper duplicating something in the standard library, an installed package, or elsewhere in the repo.
- Deleted code with no `git log -S` or usage search mentioned in the hand-off.
- A diff that renames, reformats or reorders code the request did not mention.
- .NET: a new `Application`/`Domain`/`Infrastructure`/`WebApi` project split, `IMediator.Send` or `AutoMapper` profiles added to a codebase that did not have them.
- Comments like `# Loop through users`, `// Added for ticket 123`, `# Updated to use the new client`, or a docstring that repeats the signature.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "This abstraction is needed." | The two implementations that exist today, or the test that uses the fake. | A future requirement that might arrive. |
| "Nothing else uses this, so it's safe to delete." | `git grep` over code, config, templates and DI registration, `git log -S` on the symbol, and a note on external consumers. | IDE find-references. |
| "This change is not breaking." | The list of observable behaviours that changed (signature, ordering, errors, defaults), each shown unchanged or agreed. | "Callers still compile." |
| "There's no existing helper for this." | The searches you ran (repo, stdlib, installed packages) and what they returned. | "I didn't see one." |
| "The module boundary holds." | `lint-imports` or the architecture test passing, and failing when the boundary is broken. | A diagram or a README paragraph. |
| "The design is right." | Two designs compared, with why the rejected one lost. | One design described confidently. |

## References
- [references/rules.md](references/rules.md): full rule entries with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/deep-modules.md](references/deep-modules.md): depth, the deletion test, pass-through layers, information leakage, and the honest Ousterhout vs Clean Code and Metz positions. Open when deciding whether a class, layer or split should exist.
- [references/seams-and-boundaries.md](references/seams-and-boundaries.md): real vs hypothetical seams, functional core and imperative shell, modular monoliths, import-linter and ArchUnitNET examples, .NET structure without templates. Open when adding an interface, a module boundary, or architecture tests.
- [references/design-it-twice.md](references/design-it-twice.md): the two-design comparison, one-way door checklist, the confirm-before-breaking message, and an ADR template. Open for any non-trivial design or hard-to-reverse decision.
