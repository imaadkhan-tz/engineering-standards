"""Pull runnable code snippets out of the skill references.

A snippet is marked in markdown by an HTML comment on the line directly
before its fence:

    <!-- snippet: py-19-settings -->
    ```python
    ...
    ```

Tests in this folder load a snippet by id, execute it, and assert the
behaviour the surrounding prose promises. `make check` fails if an anchor is
malformed, duplicated, or not used by any test.
"""
from __future__ import annotations

import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ANCHOR = re.compile(r"^<!-- snippet: ([a-z0-9][a-z0-9-]*) -->\s*$")
FENCE = re.compile(r"^```(\w+)?\s*$")


def all_snippets() -> dict[str, tuple[Path, str, str]]:
    """Map id -> (file, language, code)."""
    found: dict[str, tuple[Path, str, str]] = {}
    for md in sorted((ROOT / "skills").rglob("*.md")):
        lines = md.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = ANCHOR.match(line)
            if not m:
                continue
            sid = m.group(1)
            if sid in found:
                raise ValueError(f"duplicate snippet id {sid!r} in {md} and {found[sid][0]}")
            if i + 1 >= len(lines) or not FENCE.match(lines[i + 1]):
                raise ValueError(f"{md}:{i + 1}: snippet {sid!r} is not followed by a code fence")
            lang = FENCE.match(lines[i + 1]).group(1) or ""
            body: list[str] = []
            for j in range(i + 2, len(lines)):
                if lines[j].startswith("```"):
                    break
                body.append(lines[j])
            else:
                raise ValueError(f"{md}:{i + 1}: snippet {sid!r} has no closing fence")
            found[sid] = (md, lang, "\n".join(body) + "\n")
    return found


def code(sid: str) -> str:
    return all_snippets()[sid][2]


def load(sid: str, extra: dict | None = None) -> dict:
    """Execute a Python snippet in a fresh namespace and return that namespace."""
    path, lang, src = all_snippets()[sid]
    if lang != "python":
        raise ValueError(f"snippet {sid!r} is {lang!r}, not python")
    name = f"snippet_{sid.replace('-', '_')}"
    mod = types.ModuleType(name)
    sys.modules[name] = mod  # dataclasses and pydantic look the module up
    if extra:
        mod.__dict__.update(extra)
    exec(compile(src, f"{path}#{sid}", "exec"), mod.__dict__)
    return mod.__dict__
