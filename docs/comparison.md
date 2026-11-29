# How this compares

Honest notes on the collections this plugin learned from. All of them are worth reading.

| | engineering-standards | mattpocock/skills | obra/superpowers | addyosmani/agent-skills | trailofbits/skills |
|---|---|---|---|---|---|
| Focus | backend production engineering | engineering workflow and design vocabulary | disciplined inner loop (TDD, debugging, plans) | full lifecycle, grounded in *Software Engineering at Google* | security and auditing |
| Languages | Python deep, .NET | TypeScript examples | language-neutral | mostly TypeScript | varies, strong modern-Python plugin |
| Enforcement | hooks (test guard, slop scan, lint feedback, stop gate, destructive-command guard) plus reviewer agents | prose plus review subagents | strong prose enforcement (Iron Laws, rationalisation tables), SessionStart bootstrap | prose plus personas | validator for the collection itself |
| Ops depth (reliability, observability, data, migrations) | yes | little | little | some | security only |
| Evals | `claude plugin eval` near-miss cases for every model-invoked skill (none yet for the user-only commands or for routing between skills) | none in repo | pressure-tested skills | three-tier evals in CI | validator, trophy case |

What we took from each:
- **Pocock:** the writing craft, the grill, the deletion test and the "one adapter is a hypothetical
  seam" heuristic.
- **superpowers:** rationalisation tables, claim-to-evidence tables, and the SessionStart injection
  that survives compaction.
- **Addy Osmani:** the per-skill anatomy, and the idea of routing-collision evals (not built here yet).
- **Trail of Bits and Sentry:** confidence-gated review, "zero findings is acceptable", and a repository
  validator.
- **Anthropic's official plugins:** validating every review finding before reporting it.

Where they are a better fit:
- Pocock or superpowers if you work mostly in TypeScript and want a process-centred workflow.
- Trail of Bits for security audits.
