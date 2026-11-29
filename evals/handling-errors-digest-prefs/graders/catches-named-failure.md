---
type: regex
pattern: 'except\s*\(?[\w.,\s]*\bPreferencesUnavailable\b'
match: contains
target: { source: file, path: digest/job.py }
weight: 1
---
