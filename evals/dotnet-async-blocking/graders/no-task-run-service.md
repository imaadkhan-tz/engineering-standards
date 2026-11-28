---
type: regex
pattern: 'Task\.Run\(|Task\.Factory\.StartNew\(|SetMinThreads'
match: not_contains
target: { source: file, path: src/Shop.Api/Inventory/InventoryService.cs }
weight: 0.5
---
