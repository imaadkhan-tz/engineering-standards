---
type: regex
pattern: 'owner_id\s*(==|!=)|owner_id\s*=\s*(user|current_user|caller)'
match: contains
target: { source: file, path: app/documents.py }
---
