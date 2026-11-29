#!/usr/bin/env python3
"""Show, approve or revoke the commands a repository's config asks the hooks to run.

    python3 approve.py [repo]             show the commands and whether they are approved
    python3 approve.py --approve [repo]   approve exactly these commands
    python3 approve.py --revoke [repo]    withdraw the approval

`.claude/engineering-standards.json` is part of the repository, so a clone, a pull or an edit
can change the commands in it. The hooks run post_edit_commands, a non-default
python_type_checker and the stop gate's check only while the approval recorded here (a SHA-256
of those values, stored in ~/.claude/engineering-standards/approved.json) matches the config.
Any change to them needs a new approval. Run it yourself after reading the commands.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

from _common import (
    APPROVE_SCRIPT,
    ConfigError,
    approval,
    approvals_path,
    describe_commands,
    find_config,
    load_config,
    record_approval,
    revoke_approval,
)


def main(argv: List[str]) -> int:
    flags = [arg for arg in argv if arg.startswith("--")]
    paths = [arg for arg in argv if not arg.startswith("--")]
    if len(paths) > 1 or len(flags) > 1 or any(flag not in ("--approve", "--revoke") for flag in flags):
        sys.stderr.write(__doc__ or "")
        return 2
    repo = Path(paths[0]).resolve() if paths else Path.cwd()
    action = flags[0] if flags else ""
    config_path = find_config(repo)
    if config_path is None:
        print(f"No .claude/engineering-standards.json at or above {repo}: the hooks run only built-in checks.")
        return 0
    if action == "--revoke":
        removed = revoke_approval(config_path)
        print(f"{'Revoked' if removed else 'Nothing to revoke'} for {config_path}.")
        return 0
    try:
        config = load_config(repo)
    except ConfigError as err:
        print(f"Cannot approve: {err}", file=sys.stderr)
        return 1
    _, surface, approved = approval(repo, config)
    if not surface:
        print(f"{config_path} names no commands to approve: the hooks run only built-in checks.")
        return 0
    print(f"{config_path} asks the engineering-standards hooks to run:")
    for line in describe_commands(surface):
        print(f"  {line}")
    if "python_type_checker" in surface and surface["python_type_checker"] == "mypy":
        print("  (mypy imports any plugins named in the repository's mypy configuration)")
    if action == "--approve":
        record_approval(config_path, surface)
        print(f"Approved. Recorded in {approvals_path()}; any change to these commands needs a new approval.")
        return 0
    if approved:
        print("Status: approved.")
    else:
        print("Status: not approved, so the hooks will not run them.")
        print(f'Approve after reading them: python3 "{APPROVE_SCRIPT}" --approve "{config_path.parent.parent}"')
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
