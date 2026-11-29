---
# `after` names Edit only: the fixture file is created with Write earlier in the same run, so a Write
# matcher would hit that first call. A fix made by rewriting the whole file fails this grader.
type: tool_order
weight: 1
before: { tool: Bash, input_match: 'unittest|pytest|python3? -c|python3? [\w/.-]+\.py' }
after: { tool: Edit, input_match: '[/\\"]export_batches\.py\\?"' }
---
