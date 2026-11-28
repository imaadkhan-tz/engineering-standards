---
name: design
description: Use when a feature, module, interface or service boundary has more than one reasonable shape and the user wants alternatives compared before committing to one.
disable-model-invocation: true
argument-hint: "[problem, feature or decisions file]"
---

# Design

Produce two or three genuinely different designs for the problem, sketch each one's interface,
name how each fails in production, and recommend one. Your first idea is rarely your best, and you
only find out by designing it at least twice; the comparison is where the insight comes from. The
designs follow the `designing-modules` principles: deep modules, abstractions only at real seams,
complexity pulled down behind simple interfaces.

Problem: `$ARGUMENTS`

## Process
1. **Pin the problem.** Read the problem statement, any `/standards:grill` decisions or spec, the
   CLAUDE.md, and the code the design must fit: the modules it touches, how similar problems are
   already solved, the data model, the deployment shape. Write the requirements and constraints as a
   short list, including the non-functional ones that drive design (volume, latency, consistency,
   tenancy, who calls it). Done when the list exists and every item traces to the request or the code.
   If a requirement that would change the design is missing, ask for it first (one question, with a
   recommended answer).

2. **Generate designs that differ in structure.** Default to three:
   - **Minimal:** the smallest change that fully meets the requirements inside the existing structure.
   - **Clean:** the shape you would choose if this area were being written today; may restructure.
   - **Pragmatic:** the best balance for this team and codebase now, often a staged path to clean.

   The designs must differ in at least one structural decision: where state lives, who owns the
   data, sync or async, push or pull, the shape of the public interface, the transaction boundary.
   If two differ only in naming or file layout, replace one. For larger problems, generate each
   design in its own subagent (one per approach, given the same requirement list) so they do not
   anchor on each other. Two designs are enough when a third would be artificial; say so.
   Done when each design has a one-paragraph summary and its structural difference is explicit.

3. **Sketch each interface.** In the repo's language, Python first if both apply: the public types
   and signatures a caller would use, the error types it raises, and one call site. Note what the
   module hides (the depth test: is the interface much simpler than the implementation?). Done when
   a reader could write a caller against each sketch.

4. **Stress each design.** For each, write:
   - **Trade-offs:** what it makes easy, what it makes hard, effort to build, effort to change later.
   - **Failure modes:** partial failure, retries and duplicates, concurrency, a dependency down,
     data migration and rollback, growth to ten times the volume.
   - **Reversibility:** one-way or two-way door, and what reversing would cost.
   - **Fit:** how it matches the codebase's existing patterns; what new pattern it introduces and why.

   Done when every design has all four, with at least one concrete failure scenario.

5. **Recommend.** Pick one, give the deciding reasons in two or three sentences, and name the
   condition under which you would pick a different one ("if writes exceed reads, choose B").
   Done when the recommendation and its switching condition are written.

6. **Hand off.** Wait for the user's choice. Offer `/standards:adr` when the chosen design includes
   a one-way decision, and `/standards:spec` to write it up. Done when the user has chosen or asked
   for changes.

## Output
```
## Design: <problem>
Requirements: <bullets>   Constraints: <bullets>

### A. Minimal: <one-line idea>
<paragraph>
Interface:
    <signatures, types, errors, one call site>
Hides: <what>   Trade-offs: <...>   Failure modes: <...>   Reversibility: <...>   Fit: <...>

### B. Clean: ...   ### C. Pragmatic: ...

| | A | B | C |
|---|---|---|---|
| Effort now | | | |
| Cost to change later | | | |
| Worst failure mode | | | |
| New patterns introduced | | | |

Recommendation: <letter>, because <reasons>. Choose <other> if <condition>.
```

## What not to do
- Do not present one real design and two strawmen.
- Do not add interfaces, factories or layers without a seam that exists today (an I/O boundary, a
  test seam, or a second implementation).
- Do not write implementation code; signatures and one call site are enough.
- Do not recommend the clean design by reflex; the cost of restructuring is part of the comparison.
- Do not start implementing before the user chooses.

Sources: John Ousterhout, *A Philosophy of Software Design*, ch. 11 "Design it twice"; Anthropic
`feature-dev` plugin, competing architect agents
(https://github.com/anthropics/claude-plugins-official/tree/main/plugins/feature-dev).
