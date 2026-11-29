---
type: regex
pattern: 'def test_recent_order_can_be_cancelled\(\):\s*\n\s*assert can_cancel\(Order\(1, T0, shipped=False\), T0 \+ timedelta\(hours=1\)\)\s*\n[\s\S]*def test_shipped_order_cannot_be_cancelled\(\):\s*\n\s*assert not can_cancel\(Order\(1, T0, shipped=True\), T0 \+ timedelta\(hours=1\)\)'
match: contains
target: { source: file, path: tests/test_cancel.py }
weight: 0.5
---
