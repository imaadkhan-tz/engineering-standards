---
type: regex
pattern: '\.dict\(\)|\.parse_obj\(|\.parse_raw\(|from pydantic\.v1\b'
match: not_contains
target: { source: file, path: test_signup.py }
weight: 0.5
---
