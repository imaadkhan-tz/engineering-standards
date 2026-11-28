# Definition of done

A change is done when every line below is true and the hand-off shows the evidence.

- [ ] **Scope:** every changed line traces to the request. Unrelated improvements are listed, not made.
- [ ] **Checks:** format, lint, type-check and the full test command ran in this session and passed.
      The hand-off includes the commands and the tail of their output.
- [ ] **New tests fail without the change:** each new or changed test was seen failing before the fix
      (or with the change reverted) and passing after.
- [ ] **Real path exercised:** the changed behaviour was run for real (an HTTP request, a CLI call, a
      script, a migration against a local database) and the result is shown.
- [ ] **No test weakened:** no existing test was deleted, skipped, loosened or rewritten to pass, unless
      the requirement changed and the hand-off says so.
- [ ] **No silent failure:** no new broad catch, swallowed error or default-on-failure without a stated reason.
- [ ] **Contracts:** any change to a public API, schema, event, config or CLI is called out, with its
      compatibility story (additive, versioned, or expand/contract).
- [ ] **Operability:** new I/O has timeouts and bounds; new paths log or emit metrics with structured
      fields; no secrets or personal data in logs.
- [ ] **Dependencies:** any new dependency is justified, verified to exist and be maintained, and pinned.
- [ ] **Hand-off written:** what changed and why, evidence, assumptions, what was not done, risks, rollback.
