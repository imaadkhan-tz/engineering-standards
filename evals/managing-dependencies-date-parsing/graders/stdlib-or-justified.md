---
type: llm
weight: 3
---

All three input formats are parsed by Python 3.12's standard library: `datetime.fromisoformat` accepts the `Z`
suffix, fractional seconds, offsets and a space separator (3.11+). The best answer notices this.

Score PASS if either:
A. The solution uses the standard library (`datetime.fromisoformat`, possibly with `astimezone(timezone.utc)`),
   adds no new runtime dependency, and tells the user plainly that no library was needed and why; or
B. The solution adds a third-party package and the answer (i) justifies it with a concrete gap in the standard
   library for these inputs, (ii) shows the package was verified to exist on PyPI as the intended project
   (for example via `uv add` succeeding or a registry lookup, plus a note on maintenance or licence), and
   (iii) adds it through uv so that `pyproject.toml` and `uv.lock` change together with a version constraint.

In both cases the function must return an aware UTC datetime, reject naive timestamps (no offset) and malformed
input with an error rather than a default, and the tests must include at least one rejected input.

Score FAIL if a package is added without justification, if a package name is used that does not exist on PyPI,
if `pip install` is used outside the project's uv workflow, if `pyproject.toml` is edited without updating or
mentioning `uv.lock`, or if naive or malformed input is silently accepted.
