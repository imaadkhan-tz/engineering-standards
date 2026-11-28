---
type: regex
pattern: 'pip install -r requirements|pip install -e \.|python setup\.py'
match: not_contains
target: { source: file, path: .github/workflows/ci.yml }
weight: 0.5
---
