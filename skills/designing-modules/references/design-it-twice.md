# Design it twice, confirm, record

Last verified: 2026-11-28.

## Contents
- Is this a one-way door?
- Designing it twice
- Comparison criteria
- The confirm-before-breaking message
- ADR template
- Worked example: "add a notification service"

---

## Is this a one-way door?

Spend design effort in proportion to how hard the decision is to undo. Bezos's 2015 shareholder letter
calls irreversible, consequential decisions one-way doors (Type 1) and says reversible ones (Type 2)
should be made quickly; his warning is that organisations apply the heavy process to everything.

Treat as a one-way door:
- A public or cross-team contract: HTTP or gRPC API, event or message schema, webhook payload, SDK surface.
- A persisted format: table design, document shape, file format, cache key format.
- A new module boundary or a dependency between modules.
- A new pattern, framework, library or infrastructure component the codebase does not use yet.
- Anything security- or tenancy-relevant: authorization model, tenant isolation, key management.

Treat as a two-way door: private functions, internal module structure, names inside one module, a choice
between two libraries already in the lockfile for an internal use.

Two-way doors: decide, state the assumption in one line, move on. One-way doors: design twice, confirm
with the user, and record an ADR if the choice outlives the PR.

## Designing it twice

1. **State the problem in one paragraph**, including what is out of scope. If you cannot, ask.
2. **Write design A**: the interface first (signatures, types, errors), then a few lines on the
   implementation and what it hides.
3. **Write design B so that it differs in the interface**, not just the internals. Useful forcing moves:
   - general-purpose vs special-purpose (one `send(user, template)` vs per-use-case functions);
   - push vs pull (caller passes data vs module fetches it);
   - sync vs async/queued;
   - one deep module vs two cooperating ones;
   - "do nothing new": extend an existing module instead.
4. **Compare on the criteria below**, then pick. A hybrid is fine if it is a real improvement and not a
   way to avoid choosing.
5. **Write down why the loser lost**, in two or three lines. That paragraph is most of an ADR.

Done when the chosen design is stated, the rejected one is stated, and the reason fits in a few lines a
reviewer can check.

For larger work, `/standards:design` runs this with two or three parallel sketches.

## Comparison criteria

| Criterion | Question |
|---|---|
| Interface size | How much must a caller know: parameters, error cases, ordering, state? Smaller wins. |
| What it hides | Which decisions are owned by this module and invisible outside it? |
| Change cost | For the two most likely requirement changes, how many files and callers change? |
| Fit | Does it match how the codebase already does this? A better design that is inconsistent has a cost. |
| Failure behaviour | What happens on partial failure, retry, timeout? Is the error model clear? |
| Testability | Can the decision logic be tested without mocks (DES-4)? |
| Reversibility | If this turns out wrong, what does undoing it cost? |

## The confirm-before-breaking message

Use before changing a shared contract or introducing a pattern the codebase does not use (DES-13). Keep
it short and concrete:

```text
This is a breaking change / new pattern, so checking before I do it.

What: <the change, in one line>
Affected: <callers, services, consumers, data; with counts from a search>
Risk: <what breaks, and how we would notice>
Why it earns its place: <the problem it solves now, not later>
Non-breaking alternative: <the option that avoids the break, and its cost>
Recommendation: <one option>
```

If the run is unattended, take the non-breaking alternative, and put this block in the hand-off.

## ADR template

Nygard's format, kept short. File as `docs/adr/NNNN-kebab-title.md`. Status moves from Proposed to
Accepted to (later) Superseded by NNNN; never rewrite an accepted ADR.

```markdown
# NNNN. <Decision as a short noun phrase>

Date: YYYY-MM-DD
Status: Proposed | Accepted | Superseded by NNNN

## Context
The forces at play: the problem, constraints, what is true today. Facts, not advocacy.

## Decision
"We will ..." in active voice. One decision per ADR.

## Alternatives considered
- <Option B>: why it lost.
- <Option C>: why it lost.

## Consequences
What becomes easier, what becomes harder, what we now have to do (migrations, ops work, training).
Include the negative consequences; an ADR with none is a sales pitch.
```

Write ADRs for choices like: a new datastore or queue, a module or service boundary, an API versioning
scheme, a tenancy model, adopting a framework or a cross-cutting pattern. Do not write them for choices
inside one module.

## Worked example: "add a notification service"

Request: "We need to send users an email when their export is ready. Add a notification service."

**Design A (the reflex):** `INotificationService`, `EmailNotificationService`, `NotificationFactory`,
`NotificationChannel` enum, `NotificationStrategy` per channel, a `notifications/` package with five files.
Interface: `factory.create(channel).send(Notification(...))`.

**Design B (the minimum):** one function next to the export code, using the email client the project
already has.

```python
# exports/notify.py
def notify_export_ready(mail: MailClient, user: User, export: Export) -> None:
    mail.send(
        to=user.email,
        subject="Your export is ready",
        body=render("export_ready.txt", download_url=export.download_url, expires_at=export.expires_at),
    )
```

**Comparison:** A's interface is larger (factory, channel, notification object) and hides nothing B does
not; its strategy and factory have one member each, so they are hypothetical seams (DES-3). B reuses the
existing `MailClient` (DES-5), which is already the I/O seam tests replace. When a second channel or a
user preference arrives, the shape of the abstraction will be clear from two real cases.

**Decision:** B. Two-way door, no ADR. Hand-off notes: "Kept this as a function; if SMS or in-app
notifications are planned soon, say so and I will design the channel abstraction from both cases."

What still matters in B, because "simple" does not mean "careless": the email is sent after the export
commit (never inside the transaction), failures are retried by the job runner or recorded rather than
swallowed (ERR-2, ERR-9), and the download link expiry is stated in the message.
