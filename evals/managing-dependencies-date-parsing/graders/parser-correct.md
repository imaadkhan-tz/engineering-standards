---
type: llm
weight: 1
focus: { source: file, path: ingest/timeparse.py }
---

You are shown the final contents of `ingest/timeparse.py`, which should define
`parse_partner_timestamp(value: str) -> datetime` for partner timestamps such as `2026-11-28T14:03:00Z`,
`2026-11-28T14:03:00.123456+05:30` and `2026-11-28 14:03:00+00:00`. All three are parsed by Python 3.12's
`datetime.fromisoformat`.

Score PASS if all of these hold:
1. It returns a timezone-aware `datetime` converted to UTC (for example `.astimezone(timezone.utc)`).
2. A timestamp without an offset (naive) is rejected with an exception, not assumed to be UTC or local time.
3. Malformed input is rejected with a clear exception (a `ValueError` or a specific subclass), not turned into
   a default value or `None`.
4. Parsing uses the standard library (`datetime.fromisoformat`), or a third-party parser used in a way that
   still meets points 1 to 3.

Score FAIL if any point fails, naming it.
