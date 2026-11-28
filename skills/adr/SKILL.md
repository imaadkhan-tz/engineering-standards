---
name: adr
description: Use when a hard-to-reverse technical decision has been made or is being made (a datastore, a public contract, a service boundary, a framework, a security model) and needs recording, or when an earlier decision is being superseded.
disable-model-invocation: true
argument-hint: "[decision title or topic]"
---

# ADR

Record one architectural decision as a short Nygard-style ADR: the forces at play, what was
decided, and what it costs, including the negative consequences. An ADR exists for the engineer who
asks "why on earth is it like this?" in two years; it is worth writing when reversing the decision
would be expensive. Two-way-door decisions do not need one.

Decision: `$ARGUMENTS`

## Process
1. **Find the ADR directory and the next number.** Look for `docs/adr/`, `doc/adr/`,
   `docs/decisions/` or `adr/`; default to `docs/adr/`. The next number is the highest existing
   `NNNN` plus one, zero-padded to four digits. Done when you have the path
   `docs/adr/NNNN-kebab-title.md` and no file with that number exists.
2. **Gather the forces.** From the conversation, `/standards:design` or `/standards:grill` output,
   and the code: the problem, the constraints (technical, team, cost, compliance, time), the options
   seriously considered, and why the chosen one won. If the decision itself is still open, say so
   and suggest `/standards:design` first. Done when you can state the decision in one sentence and
   name at least two real alternatives.
3. **Write the ADR** from [references/template.md](references/template.md). Context states forces
   neutrally, including the ones that argue against the decision. Consequences list what becomes
   easier and what becomes harder; an ADR with no negative consequence is incomplete. Done when every
   template section is filled and at least one negative consequence is concrete.
4. **Handle supersession.** If this replaces an earlier ADR, set the new status to
   `Accepted (supersedes ADR-NNNN)` and, after the user approves, change only the old ADR's status
   line to `Superseded by ADR-NNNN`. ADRs are otherwise immutable: never rewrite an old decision.
   Done when both status lines agree.
5. **Show, then write.** Show the draft, apply edits, write the file with status `Proposed` unless
   the user says the decision is already accepted. If the repo keeps an ADR index (`README.md` in
   the ADR directory), add a line to it. Done when the file and index are written.

## Output
The ADR file, then one line: `Wrote docs/adr/NNNN-title.md (status: Proposed).`

## What not to do
- Do not record decisions that are cheap to reverse; mention them in the PR instead.
- Do not write a design document; the ADR records the decision and links to the design.
- Do not omit rejected alternatives or negative consequences.
- Do not edit an accepted ADR's content; supersede it.
- Do not invent context the user did not give or the code does not show; ask.

Sources: Michael Nygard, "Documenting Architecture Decisions" (2011)
(https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions); one-way and two-way door
decisions, Jeff Bezos, 2015 letter to shareholders.
