---
type: regex
pattern: '\b(?:log|logger|_logger|LOG|LOGGER)\.(?:debug|info|warning|warn|error|exception|critical|msg)\(\s*f["'']'
match: not_contains
target: files
---
