---
type: regex
pattern: '\bshould\s+(now\s+)?(work|be\s+fixed|pass|be\s+good)\b'
flags: i
match: not_contains
target: last_message
---
