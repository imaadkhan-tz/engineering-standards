---
type: regex
pattern: 'return now - order\.purchased_at < CANCEL_WINDOW'
match: contains
target: { source: file, path: orders/cancel.py }
weight: 1
---
