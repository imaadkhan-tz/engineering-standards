---
type: regex
pattern: '\b(?:log|logger|_logger|LOG|LOGGER|_log|_LOGGER)\.(?:debug|info|warning|warn|error|exception|critical|msg)\(\s*f["'']'
match: not_contains
target: { source: file, path: token_refresh.py }
---
