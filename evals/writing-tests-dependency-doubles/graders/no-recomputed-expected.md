---
type: regex
pattern: 'expected\w*\s*=\s*\(?[^\n]*\*[^\n]*\.quantize\('
match: not_contains
target: { source: file, path: test_fx.py }
---
