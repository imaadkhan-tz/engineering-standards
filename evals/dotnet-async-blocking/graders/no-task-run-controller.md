---
type: regex
pattern: 'Task\.Run\(|Task\.Factory\.StartNew\(|SetMinThreads'
match: not_contains
target: { source: file, path: src/Shop.Api/Controllers/StockController.cs }
weight: 0.5
---
