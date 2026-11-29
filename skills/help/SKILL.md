---
name: help
description: Use when the user asks what the engineering-standards plugin offers, which command or skill fits a task, or how its pieces fit together.
disable-model-invocation: true
argument-hint: "[task or question]"
---

# Help

Show what the plugin offers and point to the right piece for the user's task. If the arguments
describe a task, recommend one or two entries from the lists below with a sentence on why, then
show the lists. If there are no arguments, show the lists only. Keep the answer to the lists plus
any recommendation; do not explain the plugin's internals.

Question: `$ARGUMENTS`

## Always on
The core rules load at session start: evidence before claims, reproduce before fixing, tests are
the spec, no silent failure, plus the before, while and after-writing rules.

## Skills (load automatically when relevant)
**Workflow**
- `verifying-work`: before saying done, fixed or passing; before a PR or hand-off.
- `debugging`: something fails or behaves unexpectedly, or a fix did not work.
- `writing-tests`: adding, changing or reviewing tests, or deciding what to test.

**Design**
- `designing-modules`: creating modules, classes, interfaces or layers, or refactoring structure.
- `designing-apis`: adding or changing an HTTP or gRPC endpoint, schema, error format or webhook.
- `evolving-schemas`: migrations, table or index changes, transactions.

**Correctness and safety**
- `handling-errors`: try/except/catch, retries, fallbacks, error responses, validation.
- `securing-boundaries`: auth, user input, secrets, file or URL fetches, LLM tool calls.
- `managing-dependencies`: adding or upgrading packages, lockfiles, CI workflows.

**Operations**
- `building-reliable-services`: calls to other services, queues, health checks, timeouts, rollouts.
- `instrumenting-code`: logs, metrics, traces, or a new code path that does I/O.
- `writing-concurrent-code`: async code, tasks, threads, locks, background workers.
- `optimizing-performance`: something is slow, or adding caching, pooling or batching.

**Languages** (load by file type)
- `python-standards`: `.py` and `pyproject.toml`.
- `dotnet-standards`: `.cs`, `.csproj`, `.sln`, `Directory.*.props`.

## Commands (you run these; review and harden also start when you ask in plain words)
**Before building**
- `/standards:grill [idea]`: one question at a time until the plan is unambiguous.
- `/standards:design [problem]`: two or three genuinely different designs, compared, with a recommendation.
- `/standards:spec [feature]`: a short spec with testable acceptance criteria.
- `/standards:spec audit [spec]`: check a spec against the code: implemented, partial, missing.
- `/standards:adr [decision]`: record a hard-to-reverse decision.

**After building**
- `/standards:harden [target]`: adversarial tests aimed at breaking the change; bugs reported, not fixed;
  probes that pass offered as regression tests.
- `/standards:review [base | PR number] [task]`: fresh-context parallel review; every finding validated.

**Repository setup**
- `/standards:setup`: install the lint, type-check, test, analyzer, CI and PR templates without overwriting.
- `/standards:doctor`: check hooks, tools, config and instruction files; reports only, except
  `--approve`, which approves the commands in the repo's `.claude/engineering-standards.json`.
- `/standards:audit-claude-md`: trim CLAUDE.md / AGENTS.md to what the code cannot say.
- `/standards:learn [correction]`: turn a correction into a lint rule, test, hook or one CLAUDE.md line.
- `/standards:help [task]`: this list.

## Agents (dispatched by /review and /harden; can be used directly)
- `standards-reviewer`: the diff against these standards and the repo's own conventions.
- `spec-reviewer`: the diff against the request: missing, extra, wrong (only when there is one).
- `finding-validator`: proves or rejects one finding with evidence.
- `silent-failure-hunter`: swallowed errors, plausible defaults, lost causes, uncapped retries.
- `security-reviewer`: object-level authz, injection, deserialization, secrets, SSRF, LLM tool privilege.
- `data-reviewer`: N+1, unbounded queries, missing indexes, unsafe DDL, transactions, outbox, tenancy.
- `test-auditor`: tautological, over-mocked, change-detector or weakened tests; tests that pass without the change.
- `adversarial-tester`: writes failing-first probes under test directories only.

## Typical paths
- New feature: `/standards:grill` -> `/standards:design` -> `/standards:spec` -> build -> `/standards:harden` -> `/standards:review`.
- Bug: the `debugging` skill loads; reproduce with a failing test, fix, then `/standards:review`.
- New repo: `/standards:setup` -> `/standards:doctor` -> `/standards:audit-claude-md`.
