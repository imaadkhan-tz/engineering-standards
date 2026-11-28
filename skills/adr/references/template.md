# ADR template

Copy the block below. Keep the whole record to one or two screens. Write in full sentences;
Nygard's point is that an ADR is a conversation with a future developer.

```markdown
# NNNN. <Decision as a short noun phrase, e.g. "Use Postgres advisory locks for job leasing">

Date: YYYY-MM-DD
Status: Proposed | Accepted | Deprecated | Superseded by ADR-NNNN | Accepted (supersedes ADR-NNNN)
Deciders: <names or roles>

## Context
The forces at play, stated neutrally: the problem, the constraints (load, latency, consistency,
team skills, cost, compliance, deadlines), and what is true about the system today. Include the
forces that argue against the decision. A reader should be able to disagree with the decision
using only this section.

## Decision
"We will ..." in one or two sentences, then the essential details: scope, what it applies to, and
what it does not.

## Alternatives considered
- **<Option>**: what it is, in one sentence. Rejected because <the specific force it fails>.
- **<Option>**: ...
- **Do nothing**: what happens if we keep the current approach.

## Consequences
**Easier:** what this enables or simplifies.
**Harder:** what this costs or rules out: new operational burden, lock-in, migration work,
skills the team must acquire, failure modes we now own. At least one item, stated concretely.
**Reversal:** what it would take to undo this, and the signal that would tell us to.
**Follow-ups:** work this decision creates, with owners if known.
```

## Notes
- Statuses follow Nygard: proposed, accepted, deprecated, superseded. Superseding is the only
  edit an accepted ADR receives, and only to its status line.
- Number sequentially and never reuse a number, including for rejected proposals (keep them with
  status `Rejected` if the repo records rejections).
- Link the design document, spec or PR from the Decision section rather than repeating it.
