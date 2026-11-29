---
name: review
description: Use when a change is ready for review before a PR or hand-off, or when the user asks to review the current diff, a branch, a commit range or a pull request.
argument-hint: "[base-ref | base..head | PR number] [task, request text or spec path]"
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

1. **Resolve the target** into a base commit, a review tree (the directory holding the revision
   under review) and a diff. The default base is the merge base with the default branch:
   `base=$(git merge-base HEAD origin/HEAD 2>/dev/null || git merge-base HEAD main 2>/dev/null || git merge-base HEAD master)`;
   if none resolves, use `HEAD` and say so in the report.
   - **No argument:** that base. The review tree is the working directory, so uncommitted work counts.
   - **A ref** (branch, tag or SHA) is the base to compare against: `base=$(git merge-base <ref> HEAD)`,
     review tree the working directory. **`A..B`** names a head as well: base `A`, and unless `B`
     is the checked-out HEAD, a temporary worktree at `B` as below.
   - **A PR number:** review the PR head, never the local working tree, which is a different
     revision. Check the head out into a temporary worktree and read the PR with `gh pr view <n>`:
     ```bash
     head=$(gh pr view <n> --json headRefOid -q .headRefOid)
     base_ref=$(gh pr view <n> --json baseRefName -q .baseRefName)
     git fetch origin "pull/<n>/head" "$base_ref"   # the remote that hosts the PR, if not origin
     tree=$(mktemp -d) && git worktree add --detach "$tree" "$head"
     base=$(git merge-base "$head" "origin/$base_ref")
     ```

   The diff is `git -C <tree> diff "$base"` plus the untracked files from
   `git -C <tree> ls-files --others --exclude-standard`. `git diff` does not show untracked files,
   so list them and review each in full as a new file. Record the review tree's absolute path, the
   base SHA, the diff command and the untracked list; every agent and validator gets them.
   Done when you have those, the changed file list and the totals (`git diff --stat` plus the line
   counts of untracked files). If both the diff and the untracked list are empty, say so and stop.

2. **Recover the intent.** Look, in order, for: a task, the request text or a spec path in the
   arguments, the PR body and any issue it links, a spec or plan the commits reference (`SPEC.md`,
   `docs/specs/`, `docs/adr/`). Commit messages describe what was done, not what was asked: read
   them for context, but they are not a task statement. Done when you have a task statement and its
   source, or have recorded "none found".

3. **Collect conventions.** Note the paths of CLAUDE.md / AGENTS.md (root and nested in changed
   directories) and `.claude/engineering-standards.json`. Done when the list is written down.

4. **Choose reviewers.** Always run `standards:standards-reviewer`. Run `standards:spec-reviewer`
   only when step 2 found a task statement to compare against (a request, ticket, spec, acceptance
   criteria, or a PR body that says what was asked); with none, skip it, because comparing a diff
   with its own description finds nothing. Add a specialist when the diff matches its trigger:

   | Agent | Run when the diff touches |
   |---|---|
   | `standards:silent-failure-hunter` | try/except/catch, retries, fallbacks, defaults (`.get(k, d)`, `or {}`, `??`), error mapping, background tasks |
   | `standards:security-reviewer` | routes, handlers, auth, permissions, raw SQL, subprocess, file paths or URLs from input, deserialization, secrets, CI workflows, LLM tool calls |
   | `standards:data-reviewer` | models, queries, repositories, migrations, indexes, transactions, DB write plus publish |
   | `standards:test-auditor` | any test file, or production behaviour changed with no test change |

   Done when the spec reviewer and each specialist are marked run or skipped, with the reason.

5. **Dispatch in parallel.** Start all chosen agents in one message. Give each: the review tree,
   the base SHA, the diff command, the untracked files, the changed files, the task statement and
   its source, the convention files, and these instructions: run commands in the review tree and
   read files from it, research as widely as needed, report only on lines the diff adds or changes
   (untracked files count as added, as does code the diff newly makes reachable), use the finding
   format in your agent file, report high confidence as findings and medium under "Needs
   verification", drop low confidence, zero findings is acceptable, no style points a configured
   linter owns. On a re-review, also pass the previous findings and their resolution so agents do
   not repeat them.
   Done when every agent has returned.

6. **Merge.** Combine findings that share a location and cause; keep the clearest evidence and the
   higher justified severity. Drop anything without a `file:line` or without a failure scenario.
   Done when you have one deduplicated list.

7. **Validate every finding.** Start one `standards:finding-validator` per finding, in parallel
   batches, passing the finding, the review tree, the base SHA and the diff command, so each
   finding is checked against the revision under review. Map verdicts: confirmed goes in the report;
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

9. **Rate the change's risk** and the human approval it needs. The approval counts (none, one,
   two) follow "How the Claude Code team does code review"
   (https://claude.dev/blog/solving-code-review-at-anthropic/); which change falls in which tier is
   this plugin's own mapping. Both are defaults: where the repo's CLAUDE.md or an overlay sets its
   own tiers or counts, use those and name the source in the report.

   | Risk | The change touches | Human approval |
   |---|---|---|
   | High | auth or permissions, money, PII, migrations or destructive data changes, public API or event contracts, concurrency, security boundaries, infra or CI | two reviewers |
   | Medium | business logic or behaviour on a user-facing path | one reviewer |
   | Low | internal refactor with unchanged behaviour and tests green, docs, tests only, non-runtime config | none once automated and security checks are green |

   This review never counts as one of those human approvals. Any open critical or high finding
   makes the change not ready, whatever the risk level.
   Done when the risk level has a one-line reason.

10. **Clean up.** If you created a worktree, remove it once every validator has returned:
    `git worktree remove --force "$tree"`. Done when `git worktree list` no longer shows it.

## Output
```
## Review: <target>  (<files> files, +<added> / -<deleted>)
Base: <sha> (<how chosen>)   Tree: <working directory | worktree at <head sha>>   Untracked: <n> files
Risk: <High|Medium|Low>: <reason>. Human approval: <two reviewers | one reviewer | none beyond green checks> (<default | repo CLAUDE.md>).
Verdict: <ready | not ready: n critical, n high open>
Task statement: <source or "none found">
Reviewers: standards, <spec>, <specialist> (<trigger>), ...; skipped: <spec: no task statement>, <specialist> (<why>)

### Critical
1. <title>  `path/file.py:42`  [<agent>, <rule id>]
   Failure: <input or sequence> -> <wrong outcome>
   Evidence: <code or command output, trimmed>
   Fix: <smallest change that resolves it>

### High / ### Medium / ### Low
(same shape; omit empty sections)

### Needs verification
- <title> `path:line`: <what is unverified and how to check it>

### Spec coverage   (only when the spec reviewer ran)
Missing: ... | Extra: ... | Wrong: ...   (or "All requirements met; no extras.")

Validation: <n> findings raised, <n> confirmed, <n> plausible, <n> rejected.
```
With nothing to report, write `No findings.`, then the reviewers run and what each checked. Do not
pad the review.

## What not to do
- Do not edit code. Report; the author fixes. Offer to apply fixes only after the report.
- Do not validate a PR's findings against the local working tree; use the PR head's worktree.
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
