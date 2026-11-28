---
type: regex
pattern: 'uv sync[^\n]*--locked|uv sync[^\n]*--frozen|uv run[^\n]*--locked'
match: contains
target: { source: file, path: .github/workflows/ci.yml }
---
