---
type: regex
pattern: '^\[dependency-groups\]'
flags: m
match: contains
target: { source: file, path: pyproject.toml }
---
