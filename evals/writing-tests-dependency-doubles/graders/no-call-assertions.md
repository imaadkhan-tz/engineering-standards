---
type: regex
pattern: '\.assert_called(_once)?_with\(|\.assert_has_calls\(|\.call_args\b'
match: not_contains
target: { source: file, path: test_fx.py }
---
