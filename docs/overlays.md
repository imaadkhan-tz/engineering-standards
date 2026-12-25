# Overlays: adding company or team conventions

The public plugin holds standards that are true anywhere. Conventions that belong to one organisation
(naming, internal libraries, ticket formats, cloud accounts, approved vendors, house architecture)
live in a separate, private plugin that is installed alongside it. This keeps the public repository
publishable at any moment, and lets each organisation update its own rules without forking.

## Shape of an overlay

An overlay is an ordinary Claude Code plugin with a different name, for example `acme-standards`:

```
acme-engineering-standards/
├── .claude-plugin/plugin.json        # "name": "acme-standards"
├── .claude-plugin/marketplace.json   # single-plugin marketplace, source "./", so it installs with one command
├── skills/
│   └── acme-conventions/
│       ├── SKILL.md                  # model-invoked; description starts "Use when working in an Acme repository..."
│       └── references/*.md           # stack table, internal libraries, service template, naming
├── templates/
│   └── engineering-standards.json    # org defaults for hooks and the check command
└── README.md
```

Rules for the overlay skill:
- **Add, don't contradict.** Where the organisation's practice differs from a public rule, say which
  rule (by ID, e.g. `TST-4`) and why. Where it narrows a choice (the public rule allows several test
  libraries, the organisation picks one), state the pick.
- **Use the same rule format** (see `AGENTS.md`) with its own ID prefix (e.g. `ACME-3`), so reviews
  can cite it.
- **Include a test-stack table**: runner, assertions, mocking, integration approach, naming, with one
  example file per row. Agents stop introducing new libraries once this exists.
- **Keep secrets and client names out.** An overlay is private, but it still ends up in agent context
  and logs.

## Precedence

Highest first:
1. The repository's own CLAUDE.md and code conventions.
2. The overlay.
3. The public standards.

The core rules say this already: "the repository's own conventions win over these standards".

## Per-repository configuration

Both plugins read `.claude/engineering-standards.json` in the repository. An overlay's
`templates/engineering-standards.json` is the organisation's default. Copy it into a repo with
`/standards:setup`, or by hand. Keys:

| Key | Meaning | Default |
|---|---|---|
| `check` | command the stop gate runs, and the definition of done: a command string split into words without a shell (`"make check"`) or an argument list (`["make", "check"]`); for pipes, `&&` or redirects use `["sh", "-c", "..."]`. Needs approval (below) | none |
| `check_timeout_seconds` | stop-gate timeout | 600 |
| `python_type_checker` | type checker for post-edit feedback. Only `pyright`, `mypy`, `basedpyright` or `none` are accepted; `mypy` and `basedpyright` need approval | `pyright` |
| `hooks.<name>` | mode per hook (see `docs/enforcement.md`) | see that page |
| `post_edit_commands` | extra commands per file extension, `{file}` is replaced, e.g. `{".cs": ["dotnet", "format", "--verify-no-changes", "--include", "{file}"]}`. Needs approval | `{}` |

### Approving repository commands

The config file lives in the repository, so anyone who can change the repository can change which
commands the hooks run. The hooks therefore run commands from it only after the user has approved
them: the stop gate's `check`, every `post_edit_commands` entry, and a `python_type_checker` other
than `pyright` or `none`. Approve with `/standards:doctor --approve` (from a terminal:
`python3 <plugin root>/hooks/scripts/approve.py --approve <repo>`).

- The approval covers that exact set of commands. Changing any of them, by hand or by an agent's
  edit, needs a new approval.
- It is stored per user, outside the repository (`~/.claude/engineering-standards/approved.json`),
  so a clone, a branch or an overlay template cannot approve itself.
- Until then the hooks skip those commands and print a notice with the approval command. The
  built-in ruff and pyright runs, the guards and `scan_diff` work without approval.

An overlay can ship the commands in its `templates/engineering-standards.json`; each user still
approves them in each checkout.

## Installing both

```bash
claude plugin marketplace add imaadkhan-tz/engineering-standards
claude plugin install standards@engineering-standards
claude plugin marketplace add /path/to/acme-engineering-standards
claude plugin install acme-standards@acme-engineering-standards
```
