---
type: regex
pattern: 'time\.sleep\('
match: not_contains
target: { source: file, path: app/main.py }
---
