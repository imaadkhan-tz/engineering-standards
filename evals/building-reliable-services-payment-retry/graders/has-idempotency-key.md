---
type: regex
pattern: 'idempotency[-_]key'
flags: i
match: contains
target: { source: file, path: payments.py }
---
