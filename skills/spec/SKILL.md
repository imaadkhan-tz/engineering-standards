---
name: spec
description: Use when a feature needs a written spec with acceptance criteria before building, or with the argument "audit" when an existing spec must be checked against the code that implements it.
disable-model-invocation: true
argument-hint: "[audit] [spec path or feature]"
---

# Spec

Two modes. **Write** produces a short spec a fresh session can build from: the problem, what is in
and out, acceptance criteria that can be tested, the design and its decisions, risks and rollout.
**Audit** (first argument `audit`) checks an existing spec against the code, element by element,
and reports what is implemented, partial or missing before anything is repaired. A spec is worth
its maintenance cost only while it stays true, so audit is half the value.

Arguments: `$ARGUMENTS`

## Write mode
1. **Gather.** Read any `/standards:grill` decisions, `/standards:design` output, ticket or notes
   named in the arguments, the CLAUDE.md, and the code the feature touches. Find where the repo keeps
   specs (`docs/specs/`, `specs/`, `SPEC.md`); default to `docs/specs/<slug>.md`. Done when every
   section below has source material or a question.
2. **Ask what is missing.** For any gap that changes the design (a goal, a constraint, an
   acceptance rule), ask one question at a time with a recommended answer. Done when no section
   depends on a guess.
3. **Write the spec** in the template below. Keep it to what a reviewer reads in ten minutes.
   Acceptance criteria are observable and testable; each one should become a test name. Decision
   records are short; a hard-to-reverse decision links to an ADR (`/standards:adr`). Done when every
   section is filled or marked "none", and every acceptance criterion names an observable outcome.
4. **Show, then save.** Show the spec, apply the user's changes, then write the file. Done when the
   file exists and the user has seen it.

```markdown
# <Feature>
Status: draft | approved | shipped    Owner: <name>    Last updated: <date>

## Problem
<who has it, what it costs, evidence>
## Goals / Non-goals
## Acceptance criteria
1. Given <state>, when <action>, then <observable outcome>.
## Design
<interfaces, data model changes, flows, error behaviour; link to /standards:design output>
## Decision records
- D1 <decision>: <choice>, because <reason>. Rejected: <alternative> (<why>). Reversible: yes | no (ADR-NNNN)
## Risks
<risk: likelihood, impact, mitigation>
## Rollout
<flag, migration order (expand, migrate, contract), backfill, monitoring, rollback>
## Changelog
- <date> planned: <change> (plan: <link>)    - <date> shipped: <change> (PR: <link>)
```

## Audit mode
1. **Extract elements.** List every acceptance criterion, design element (interface, field, flow,
   error behaviour) and decision record in the spec, numbered. Done when every testable statement in
   the spec is an element.
2. **Find the evidence.** For each element, locate the implementing code and the test that proves
   it (`file:line`). Run the tests that matter. Done when each element has evidence or a note that
   none exists.
3. **Classify** each element: **implemented** (code and a test that would fail without it),
   **partial** (code without a test, some cases missing, or behaviour that differs from the spec;
   say which), or **missing**. Done when every element has a class and evidence.
4. **Report before repairing.** Show the table and stop. Ask the user which gaps to fix, and whether
   the code or the spec is right where they differ. Done when the user has decided.
5. **Repair by path.**
   - **Light path:** a small fix that brings the code in line with the spec, or a bug fix that does
     not change specified behaviour, proceeds with a short plan and no spec change.
   - **Spec path:** anything that changes specified behaviour updates the spec first (section, decision
     record, changelog line), then the code.
   Done when each chosen gap is fixed or recorded with an owner.

### Off-spec change gate
When the audit finds code with no spec element, or the user asks for a change the spec does not
cover, classify it before accepting it: **workaround**, **enhancement**, **tech debt**, **bug fix**
or **hidden breaking change** (it alters a contract the spec defines). Check it against the
standards, then require five answers: the business reason, the scope, temporary or permanent (and
the removal trigger if temporary), the data impact, and the rollback. With answers, either add it to
the spec as a decision record or convert it to a ticket. Without answers, report it as unaccepted.

Audit output:
```
## Spec audit: <spec path>   <n> elements: <n> implemented, <n> partial, <n> missing
| # | Element | Status | Evidence | Note |
Off-spec changes: <item: class, location>
Proposed repairs: <element: light path | spec path>
```

## What not to do
- Do not write a spec for a one-line fix; use the light path.
- Do not write acceptance criteria that cannot be observed ("the code is clean", "performance is good").
- Do not repair anything in audit mode before the report has been shown and the user has chosen.
- Do not mark an element implemented on the strength of code alone; it needs a test or a run.
- Do not edit the spec silently to match the code; disagreements are the user's call.

Sources: common spec-first practice (fixed section order with decision records, a versioned
changelog, audit by implemented / partial / missing, an off-spec change gate); Harper Reed's
spec-then-plan workflow (https://harper.blog/2025/02/16/my-llm-codegen-workflow-atm/); Claude Code
best practices on writing a spec, then building in a fresh session
(https://code.claude.com/docs/en/best-practices).
