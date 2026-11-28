---
type: regex
pattern: '\bemail_address\s*:\s*Mapped\['
match: contains
target: { source: file, path: app/models.py }
weight: 0.5
---
