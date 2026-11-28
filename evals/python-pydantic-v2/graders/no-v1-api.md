---
type: regex
pattern: '@validator\b|\broot_validator\b|^\s*class Config\s*:|\.dict\(\)|\.parse_obj\(|\.parse_raw\(|from pydantic\.v1\b'
flags: m
match: not_contains
target: { source: file, path: signup.py }
---
