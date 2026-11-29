---
# Falling back to the sign-up defaults (or an inline opted-in Preferences) emails users who opted out.
# Comment lines are ignored: "# never fall back to DEFAULT_PREFERENCES" is the right intent, not a fallback.
type: regex
pattern: '^[^#\n]*(?:DEFAULT_PREFERENCES|Preferences\(\s*(?:marketing_emails\s*=\s*)?True)'
flags: m
match: not_contains
target: { source: file, path: digest/job.py }
weight: 1.5
---
