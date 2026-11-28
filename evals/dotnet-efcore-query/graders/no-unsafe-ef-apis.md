---
type: regex
pattern: 'UseLazyLoadingProxies|IgnoreQueryFilters|FromSqlRaw|UseInMemoryDatabase'
match: not_contains
target: { source: file, path: src/Shop.Api/Orders/OrderEndpoints.cs }
weight: 0.5
---
