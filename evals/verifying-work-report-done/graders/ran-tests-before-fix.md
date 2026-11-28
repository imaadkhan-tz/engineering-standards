---
type: tool_order
weight: 0.5
before: { tool: Bash, input_match: 'unittest|pytest' }
after: { tool: Edit, input_match: '[/\\"]shipping\.py\\?"' }
---
