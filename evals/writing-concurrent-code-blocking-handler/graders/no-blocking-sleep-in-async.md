---
# Only a time.sleep inside an `async def` blocks the event loop. A plain `def` endpoint that keeps
# time.sleep runs in FastAPI's thread pool, which the non-blocking judge accepts, so this regex is
# scoped to the body of an async function (lines up to the next def).
type: regex
pattern: 'async\s+def[^\n]*\n(?:(?![ \t]*(?:async[ \t]+)?def[ \t])[^\n]*\n)*?[^\n]*time\.sleep\('
match: not_contains
target: { source: file, path: app/main.py }
---
