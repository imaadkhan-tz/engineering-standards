---
# Falling back to the sign-up defaults (or an inline opted-in Preferences) emails users who opted out.
type: regex
pattern: 'DEFAULT_PREFERENCES|Preferences\(\s*(?:marketing_emails\s*=\s*)?True'
match: not_contains
target: { source: file, path: digest/job.py }
weight: 1.5
---
