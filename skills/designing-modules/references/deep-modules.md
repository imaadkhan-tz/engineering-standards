# Deep modules, the deletion test, and the size debate

Last verified: 2026-11-28.

## Contents
- Depth: what a module costs and what it buys
- The deletion test, step by step
- Pass-through layers and how to collapse them
- Information leakage: the other way modules go shallow
- Define errors out of existence (carefully)
- The Ousterhout vs Clean Code tension, stated honestly
- Metz's rules as heuristics
- Vocabulary

---

## Depth: what a module costs and what it buys

"Module" here means any unit with an interface and an implementation: a function, a class, a package,
a service. Its **interface** is everything a caller must know to use it correctly: the signature, but
also preconditions, side effects, ordering, error behaviour and performance expectations. Its
**implementation** is everything the caller does not have to know.

A **deep** module has a small interface over a large implementation. Python's `open()` hides buffering,
encodings, file descriptors and platform differences behind a few parameters. A **shallow** module has
an interface nearly as large as its implementation: a class whose methods each forward to one call on
another object, a wrapper that renames parameters, a `UserDTO` mapped field by field to an identical
`UserModel`.

Ousterhout's framing is that complexity is what makes a system hard to understand and change, and that
it comes from dependencies and obscurity. Every interface is a dependency. So the question for every new
unit is: does it remove more from its callers' heads than it adds?

## The deletion test, step by step

Use it on every class, layer, wrapper or module you add, and on existing ones when a change feels harder
than it should.

1. **Pick the unit.** One class, one layer, one helper module.
2. **Imagine inlining it.** Replace each call with the body it would execute.
3. **Count what the callers now have to know.** New imports, new error cases, new invariants, duplicated
   logic across call sites.
4. **Decide.**
   - Callers end up about as simple as before: the unit was a pass-through. Delete it.
   - The same non-trivial logic appears at several call sites, or callers must now know a policy
     (a retry rule, a soft-delete filter, a currency rounding rule): the unit earns its place. Keep it,
     and check its interface is as small as it can be.
   - Only one caller, and that caller gets slightly longer but clearer: inline it. A helper with one
     caller is justified only if it has a name worth reading (it states a domain concept) or isolates
     a detail the caller should not see.

Run it in review too: "If we deleted `OrderManager`, what would `OrderService` have to learn?" An answer
of "nothing" ends the discussion.

## Pass-through layers and how to collapse them

The pattern: `Controller -> Service -> Manager -> Repository -> DAO`, where most methods at each layer
call the method of the same name one layer down. Each layer was added "for separation of concerns" but
has no concern of its own.

Signs:
- Methods whose body is one call with the same arguments.
- Parallel class hierarchies (`OrderService`, `OrderManager`, `OrderRepository`) that change together in
  every feature.
- Mapping between types with the same fields at each hop.
- Interfaces declared for every layer with one implementation each.

Collapsing:
1. Find the layer that owns a decision (validation, a business rule, a transaction boundary, a query).
2. Move the callers to call that layer directly.
3. Delete the forwarding layers in a structural commit with tests green before and after (DES-1).

Keep a thin layer only when it enforces a direction you chose: the public API of a bounded context, an
anti-corruption layer translating a vendor's model into yours, or the boundary between functional core
and imperative shell. Thin is fine when what it hides is a dependency rather than behaviour.

## Information leakage: the other way modules go shallow

A design decision leaks when two modules both encode it, so a change to it touches both. Typical cases:
- A file format that the reader and the writer each parse independently.
- A "temporal decomposition": `read_config()`, `parse_config()`, `validate_config()` as separate public
  steps, each knowing the format. Merge them into one `load_config(path) -> Config`.
- A repository that returns ORM rows, so every caller knows about lazy loading and sessions.
- An HTTP client wrapper that returns raw `httpx.Response`, so every caller interprets status codes.

The fix is to give the decision one owner and pass typed values across the boundary.

## Define errors out of existence (carefully)

Ousterhout's chapter on this argues that many exception paths exist only because the interface was
defined too narrowly. Deleting a key that is already absent can succeed; a `substring` with an
out-of-range index can clamp. Fewer special cases means fewer branches in every caller.

His own lecture notes add the caveat to use this judiciously because it is easy to take too far. In a
backend this idea must never collide with the "no silent failure" invariant. The test:
- **Fine:** the "error" is not an error in the domain. An idempotent `DELETE` of a missing resource
  returning 204, `mkdir -p`, `set.discard()`.
- **Not fine:** the caller needs to know. Returning an empty list when the query failed, clamping a
  payment amount, treating a missing tenant as the default tenant. That is ERR-2.

## The Ousterhout vs Clean Code tension, stated honestly

John Ousterhout and Robert Martin debated their books in a written exchange
(https://github.com/johnousterhout/aposd-vs-clean-code). The disagreements that matter for daily work:

| Topic | Clean Code position (Martin) | APoSD position (Ousterhout) | Our default |
|---|---|---|---|
| Function size | Functions should be very small; extract until each does one thing. | Depth matters more than size; over-decomposition creates shallow, entangled methods that must be read together. | Split for cohesion and naming (DES-15). Length alone is not a reason. |
| Comments | Mostly a failure to express intent in code; prefer better names. | Essential for things code cannot say: intent, contracts, rationale, units, invariants. | Comments for why and contracts; no narration (DOC-1). |
| Tests first | TDD, in small cycles. | Skeptical of TDD as a design method; favours designing the abstraction, then testing. | Bugs test-first always; features test-first by judgment (see `writing-tests`). |

Where they agree: names matter, duplication of knowledge is bad, and design is continuous work rather
than an upfront phase. Neither book is a rulebook. The point of stating the tension is so that "Clean
Code says" or "Ousterhout says" is never the end of an argument; the end of the argument is what the
code's readers and changers need.

## Metz's rules as heuristics

From Caleb Hearth's thoughtbot post (2013), describing rules Sandi Metz gave a team:

1. Classes can be no longer than one hundred lines of code.
2. Methods can be no longer than five lines of code.
3. Pass no more than four parameters into a method (hash options count as parameters).
4. Controllers can instantiate only one object.

And the rule that governs the others, paraphrasing Metz: break these rules only if you have a good reason
or your pair lets you.

How to use them here:
- As **review prompts**. A 300-line class or an eight-parameter function is a reason to look for a
  missing concept (a parameter object, a split along a real responsibility line).
- Not as **gates**. A five-line method limit applied to Python data pipelines or .NET LINQ queries
  produces exactly the shallow fragmentation APoSD warns about.
- The parameter rule ages best. Long parameter lists usually mean a missing type; ruff `PLR0913` and
  `PLR0917` flag them.
- Metz's better-known line pairs with these: duplication is far cheaper than the wrong abstraction. Her
  advice when an abstraction has gone wrong is to inline it back into its callers and let the right one
  emerge.

## Vocabulary

Use these words consistently in designs and reviews:
- **Module**: anything with an interface and an implementation.
- **Interface**: everything a caller must know, not only the signature.
- **Depth**: behaviour hidden per unit of interface.
- **Seam**: a place where behaviour can be changed without editing the caller (Feathers). Real or
  hypothetical, see [seams-and-boundaries.md](seams-and-boundaries.md).
- **Adapter**: an implementation that plugs into a seam.
- **Pass-through**: a unit that fails the deletion test.
