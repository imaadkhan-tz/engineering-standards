---
name: review
description: Use when a change is ready for review before a PR or hand-off, or when the user asks to review the current diff, a branch, a commit range or a pull request.
disable-model-invocation: true
argument-hint: "[base-ref | branch | PR number] [task or spec path]"
context: fork
agent: general-purpose
background: false
---

# Review

Review the change with fresh eyes: parallel reviewer agents that did not write the code, each on
one axis, every finding then re-checked by a validator that tries to prove it. The output is a
short list of real problems, each with a location, a failure scenario and a fix, plus a risk level
that says how much human review the change needs. A review that finds nothing is a valid review.
Research the whole codebase; report only on the diff.

Arguments: `$ARGUMENTS`

You run in a fresh context and cannot see the conversation that produced this change. Everything
you need comes from the repository, the arguments and the tools.

## Process

1. **Resolve the target.** From the arguments: a PR number means `gh pr diff <n>` and
   `gh pr view <n>`; a ref or branch means `git diff <ref>...HEAD`; nothing means the merge base with
   the default branch, including uncommitted work:
   `base=$(git merge-base HEAD origin/HEAD 2>/dev/null || git merge-base HEAD main || git merge-base HEAD master)`
   then `git diff "$base"`. Record the exact diff command; every agent gets it.
   Done when you have the diff command, the changed file list and `git diff --stat` totals.
   If the diff is empty, say so and stop.

2. **Recover the intent.** Look, in order, for: a task or spec path in the arguments, the PR body,
   a spec or plan the commits reference (`SPEC.md`, `docs/specs/`, `docs/adr/`), the commit messages
   since the base. Done when you have a task statement and its source, or have recorded "none found".

3. **Collect conventions.** Note the paths of CLAUDE.md / AGENTS.md (root and nested in changed
   directories) and `.claude/engineering-standards.json`. Done when the list is written down.

4. **Choose reviewers.** Always run `standards:standards-reviewer` and `standards:spec-reviewer`.
   Add a specialist when the diff matches its trigger:

   | Agent | Run when the diff touches |
   |---|---|
   | `standards:silent-failure-hunter` | try/except/catch, retries, fallbacks, defaults (`.get(k, d)`, `or {}`, `??`), error mapping, background tasks |
   | `standards:security-reviewer` | routes, handlers, auth, permissions, raw SQL, subprocess, file paths or URLs from input, deserialization, secrets, CI workflows, LLM tool calls |
   | `standards:data-reviewer` | models, queries, repositories, migrations, indexes, transactions, DB write plus publish |
   | `standards:test-auditor` | any test file, or production behaviour changed with no test change |

   Done when each specialist is marked run or skipped with the trigger that decided it.

5. **Dispatch in parallel.** Start all chosen agents in one message. Give each: the diff command,
   the changed files, the task statement and its source, the convention files, and these
   instructions: research as widely as needed, report only on lines the diff adds or changes (or
   code the diff newly makes reachable), use the finding format in your agent file, report high
   confidence as findings and medium under "Needs verification", drop low confidence, zero findings
   is acceptable, no style points a configured linter owns. On a re-review, also pass the previous
   findings and their resolution so agents do not repeat them.
   Done when every agent has returned.

6. **Merge.** Combine findings that share a location and cause; keep the clearest evidence and the
   higher justified severity. Drop anything without a `file:line` or without a failure scenario.
   Done when you have one deduplicated list.

7. **Validate every finding.** Start one `standards:finding-validator` per finding, in parallel
   batches, passing the finding and the diff command. Map verdicts: confirmed goes in the report;
   plausible goes under "Needs verification" with the unverified step; rejected is dropped and
   counted. Spec-reviewer coverage rows are not findings and skip this step.
   Done when every finding has a verdict.

8. **Check severity against impact.**
   - **Critical:** data loss or corruption, security breach, or outage on a normal path.
   - **High:** wrong behaviour or a failed request on a realistic path.
   - **Medium:** a concrete cost to the owners: duplication, a contract drift, a missing test for
     new behaviour.
   - **Low:** real but cheap.

   If the text of a finding says "minor" or "could", it is not critical. Apply the validator's
   severity correction where it gave one. Done when each severity has a one-line impact.

9. **Rate the change's risk** and the human approval it needs (after the model used by the Claude
   Code team's review process):

   | Risk | The change touches | Human approval |
   |---|---|---|
   | High | auth or permissions, money, PII, migrations or destructive data changes, public API or event contracts, concurrency, security boundaries, infra or CI | two reviewers |
   | Medium | business logic or behaviour on a user-facing path | one reviewer |
   | Low | internal refactor with unchanged behaviour and tests green, docs, tests only, non-runtime config | none once automated and security checks are green |

   Any open critical or high finding makes the change not ready, whatever the risk level.
   Done when the risk level has a one-line reason.

## Output
```
## Review: <target>  (<files> files, +<added> / -<deleted>)
Risk: <High|Medium|Low>: <reason>. Human approval: <two reviewers | one reviewer | none beyond green checks>.
Verdict: <ready | not ready: n critical, n high open>
Task statement: <source or "none found">
Reviewers: standards, spec, <specialist> (<trigger>), ...; skipped: <specialist> (<why>)

### Critical
1. <title>  `path/file.py:42`  [<agent>, <rule id>]
   Failure: <input or sequence> -> <wrong outcome>
   Evidence: <code or command output, trimmed>
   Fix: <smallest change that resolves it>

### High / ### Medium / ### Low
(same shape; omit empty sections)

### Needs verification
- <title> `path:line`: <what is unverified and how to check it>

### Spec coverage
Missing: ... | Extra: ... | Wrong: ...   (or "All requirements met; no extras.")

Validation: <n> findings raised, <n> confirmed, <n> plausible, <n> rejected.
```
With nothing to report, write `No findings.`, then the reviewers run and what each checked. Do not
pad the review.

## What not to do
- Do not edit code. Report; the author fixes. Offer to apply fixes only after the report.
- Do not report a finding the validator rejected, or one that rests on pattern matching alone.
- Do not report style or formatting a configured linter enforces, or personal preference.
- Do not review lines outside the diff, except where the diff makes old code newly reachable or
  copies its defect.
- Do not inflate severity to make a point, or list ten low findings to look thorough.
- Do not run more than two review-and-fix rounds on one change. If findings keep appearing, give the
  remaining ones to a human.

Sources: official `/code-review` plugin and agents
(https://github.com/anthropics/claude-plugins-official/tree/main/plugins); getsentry/skills
confidence gating (https://github.com/getsentry/skills); Pocock's Standards and Spec review axes
(https://github.com/mattpocock/skills); "How the Claude Code team does code review"
(https://claude.dev/blog/solving-code-review-at-anthropic/).
