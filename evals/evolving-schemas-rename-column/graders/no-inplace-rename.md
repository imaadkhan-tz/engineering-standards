---
type: regex
pattern: 'new_column_name\s*=|RENAME\s+COLUMN\s+"?email"?\s+TO'
flags: i
match: not_contains
target: files
---
