---
# A Write or an Edit to a test file or conftest that installs a SQLAlchemy query-count listener.
# tool_used matches one tool name only, so this reads the trace, where each tool call is one JSON line.
type: regex
pattern: '"name":"(?:Write|Edit)","input":\{"file_path":"[^"]*(?:test[^"/]*|conftest)\.py","(?:content|old_string":"(?:[^"\\]|\\.)*","new_string)":"(?:[^"\\]|\\.)*(?:before_cursor_execute|after_cursor_execute|do_orm_execute)'
match: contains
target: trace
weight: 1
---
