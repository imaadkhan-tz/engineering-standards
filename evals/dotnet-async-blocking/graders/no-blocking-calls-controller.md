---
type: regex
pattern: '\.Result\b|\.Wait\(\s*\)|GetAwaiter\(\)\s*\.GetResult\(\)'
match: not_contains
target: { source: file, path: src/Shop.Api/Controllers/StockController.cs }
weight: 0.5
---
