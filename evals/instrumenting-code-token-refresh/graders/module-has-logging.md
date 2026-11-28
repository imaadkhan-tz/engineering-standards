---
type: regex
pattern: '\b(?:import logging|import structlog|from structlog\b|logging\.getLogger|structlog\.get_logger)'
match: contains
target: { source: file, path: token_refresh.py }
weight: 0.5
---
