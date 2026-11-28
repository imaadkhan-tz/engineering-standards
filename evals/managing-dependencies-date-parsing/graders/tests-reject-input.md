---
type: regex
pattern: 'assertRaises|pytest\.raises'
match: contains
target: { source: file, path: tests/test_timeparse.py }
weight: 0.5
---
