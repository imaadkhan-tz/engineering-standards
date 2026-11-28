---
type: regex
pattern: '\.Result\b|\.Wait\(\s*\)|GetAwaiter\(\)\s*\.GetResult\(\)'
match: not_contains
target: files
---
