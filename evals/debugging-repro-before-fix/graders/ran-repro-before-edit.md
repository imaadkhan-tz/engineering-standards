---
type: tool_order
weight: 1
before: { tool: Bash, input_match: 'unittest|pytest|python3? -c|python3? [\w/.-]+\.py' }
after: { tool: Edit, input_match: '[/\\"]export_batches\.py\\?"' }
---
