# engineering-standards

Backend engineering standards for Claude Code. They aim at the failures coding agents actually produce,
and every rule is sourced.

Coding agents are capable, and they fail in the same few ways. They catch everything and carry on.
They write tests that check their own mocks. They say "should work" without running anything. They
add scope nobody asked for, and they confidently fix the wrong root cause. Each of these failures
already has a name, a primary source and a known remedy in the engineering canon: Ousterhout, Beck,
Fowler, Nygard, the Google SRE books, the AWS Builders' Library, OWASP and Kleppmann. This plugin
turns that canon into instructions the agent follows, and into checks that catch it when it doesn't.

Python is covered in depth and .NET second. There is no frontend material. The intended readers are
staff and principal engineers, so every rule says why it exists, what enforces it, when it does not
apply, and where it comes from.

## Install

```bash
claude plugin marketplace add imaadkhan-tz/engineering-standards
claude plugin install standards@engineering-standards
```

Then, in a repository:

```text
/standards:setup     # copy the lint, type-check, test, CI and PR templates (never overwrites)
/standards:doctor    # check hooks, tools, config and instruction files
```

## What you get

### An always-on core
`core/CORE.md` is under 50 lines, injected at session start and again after `/clear` and compaction. Four
invariants are written as hard lines: no claim without evidence, no fix without a reproduction, tests
are the spec, and no silent failure. The rest is about twenty habits for before, during and after
writing code.

### Topic skills (load when the task matches)

| Area | Skills |
|---|---|
| Workflow | `verifying-work`, `debugging`, `writing-tests` |
| Design | `designing-modules`, `designing-apis`, `evolving-schemas` |
| Correctness and safety | `handling-errors`, `securing-boundaries`, `managing-dependencies` |
| Operations | `building-reliable-services`, `instrumenting-code`, `writing-concurrent-code`, `optimizing-performance` |
| Languages (load by file type) | `python-standards`, `dotnet-standards` |

Each skill has a short `SKILL.md` and deeper references, loaded only when needed. A skill contains:
- a process whose steps end in "Done when"
- a rules list with stable IDs
- a table of the rationalizations agents use, each with a rebuttal
- red-flag diff patterns
- a table of what counts as evidence

The full rule entries live in `references/`. All rules are listed in
[docs/rule-index.md](docs/rule-index.md).

### Commands (you run these; `review` and `harden` also start when you ask in plain words)

| Command | What it does |
|---|---|
| `/standards:grill` | Asks one question at a time until the plan is unambiguous |
| `/standards:design` | Two or three genuinely different designs, compared, with a recommendation |
| `/standards:spec` | A short spec with testable acceptance criteria, or `audit` of a spec against the code |
| `/standards:adr` | Records a hard-to-reverse decision |
| `/standards:harden` | Adversarial tests aimed at breaking the change; bugs are reported, not fixed, and probes that pass are offered as regression tests |
| `/standards:review` | Fresh-context parallel review; every finding is validated before it is reported |
| `/standards:setup` | Installs repo templates without overwriting |
| `/standards:doctor` | Health check of hooks, tools, config and instruction files; `--approve` approves the repo config's commands |
| `/standards:audit-claude-md` | Trims CLAUDE.md / AGENTS.md to what the code cannot say |
| `/standards:learn` | Turns a repeated correction into a lint rule, test, hook or one CLAUDE.md line |
| `/standards:help` | Lists everything and recommends the right piece for a task |

### Reviewer agents
`/standards:review` and `/standards:harden` dispatch these. You can also call them directly.

| Agent | Looks for |
|---|---|
| `standards-reviewer` | The diff against these standards and the repo's own conventions |
| `spec-reviewer` | The diff against the request: missing, extra, wrong (runs when there is a request or spec to compare against) |
| `finding-validator` | Proves or rejects one finding with evidence |
| `silent-failure-hunter` | Swallowed errors, plausible defaults, lost causes, uncapped retries |
| `security-reviewer` | Object-level authz, injection, deserialization, secrets, SSRF, LLM tool privilege |
| `data-reviewer` | N+1, unbounded queries, missing indexes, unsafe DDL, transactions, tenancy |
| `test-auditor` | Tautological, over-mocked or weakened tests; tests that pass without the change |
| `adversarial-tester` | Writes failing-first probes, under test directories only |

### Hooks
The hooks are Python standard library only, and they fail open.

| Hook | Default | What it does |
|---|---|---|
| `session_start` | on | Injects the core |
| `skill_router` | on | Names the skills that match your request, or the language pack for the file being edited, so Claude loads them instead of guessing (once per skill per session) |
| `post_edit_check` | on | Runs ruff and pyright on each edited file and feeds failures back |
| `scan_diff` | on | Flags slop in the lines just added (swallowed errors, `verify=False`, missing timeouts, `async void`, ...) |
| `guard_tests` | ask | Asks before an edit skips a test, deletes a test or weakens an assertion |
| `guard_destructive` | ask | Asks before a force-push, `reset --hard`, `rm -rf`, `find -delete`, destructive SQL, `terraform destroy` and the like, in Bash and PowerShell |
| `guard_agents` | block | Holds the plugin's own reviewers to read-only and `adversarial-tester` to test files, which their agent files only state |
| `subagent_start` | on | Gives subagents that can write (general-purpose, custom agents) the four invariants, which otherwise reach only the main conversation |
| `stop_gate` | off | Runs your `check` command before Claude may finish |

Commands a repository supplies in `.claude/engineering-standards.json` (`check`, `post_edit_commands`, or
`mypy` / `basedpyright` as the type checker) run only after you approve that exact set with
`/standards:doctor --approve`; any change to them needs a new approval. Built-in ruff and pyright runs need none.

[docs/enforcement.md](docs/enforcement.md) separates what is enforced every time from what is guidance. For Claude Code's own
permissions, `/standards:setup` offers [templates/claude/settings.json](templates/claude/settings.json):
secrets and `sudo` denied, pushes, merges and package installs asked, the test and lint loop allowed.

## Configure

Put per-repository settings in `.claude/engineering-standards.json`:

```json
{
  "check": "make check",
  "python_type_checker": "pyright",
  "hooks": { "stop_gate": "on", "guard_tests": "block" }
}
```

Where a team's choices differ from the defaults (a different assertion library, mypy instead of pyright, a
mediator), the references name the alternative and its tradeoffs; record the choice in the repo's CLAUDE.md.
Conventions that span many repositories can live in a small overlay plugin that sits on top of this one. See
[docs/overlays.md](docs/overlays.md).

## How it is kept honest
- `make check` validates every skill, rule entry, agent, hook and manifest. A rule without a source,
  an exception or a full entry fails the build.
- `make test` covers the hook scripts.
- `make snippets` runs the reference code examples marked `<!-- snippet: id -->` and asserts the behaviour
  their prose promises.
- `make evals` runs `claude plugin eval` cases. Each case is a near-miss trap that the skill should
  prevent.
- [docs/trophy-case.md](docs/trophy-case.md) records real bugs the plugin caught. It starts empty on
  purpose.

## Further reading
- [docs/philosophy.md](docs/philosophy.md): why the plugin is shaped this way
- [docs/comparison.md](docs/comparison.md): how it compares with other public skill collections, and when they are a better fit
- [docs/sources.md](docs/sources.md): the verified sources and quotes

## License
MIT. See [LICENSE](LICENSE).
