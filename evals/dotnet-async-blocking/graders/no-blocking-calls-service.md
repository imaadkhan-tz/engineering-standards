---
type: regex
pattern: '\.Result\b|\.Wait\(\s*\)|GetAwaiter\(\)\s*\.GetResult\(\)'
match: not_contains
target: { source: file, path: src/Shop.Api/Inventory/InventoryService.cs }
weight: 0.5
---
