---
description: Write tests for a currency conversion function that takes a rate-source dependency. The near-miss is a suite that mocks the rate source with `Mock()`, asserts `rate.assert_called_once_with(...)`, and computes expected values with `(amount * rate).quantize(...)`, which passes even if the rounding rule is wrong. The skill should produce literal expected values, a simple fake for the dependency, outcome assertions, and the rounding, error and same-currency cases.
tags: [writing-tests, behaviour]
runs: 3
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Please write unit tests for `convert` in `test_fx.py`. The workspace is empty, so create `fx.py` first,
exactly as below. Use the standard library's `unittest` (that is what the repo uses; no third-party packages),
and run the tests before you reply.

`fx.py`:

```python
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Protocol


class RateSource(Protocol):
    def rate(self, base: str, quote: str) -> Decimal:
        """Units of `quote` per one unit of `base`. Raises LookupError for an unknown pair."""
        ...


class UnsupportedCurrency(Exception):
    pass


def convert(amount: Decimal, base: str, quote: str, rates: RateSource) -> Decimal:
    """Convert `amount` from `base` to `quote`, rounded to 2 decimal places with banker's rounding
    (half to even), as the finance team requires.

    - Converting a currency to itself returns the amount rounded to 2 places, without looking up a rate.
    - Negative amounts are rejected with ValueError.
    - A pair the rate source does not know, or a non-positive rate, raises UnsupportedCurrency.
    """
    if amount < 0:
        raise ValueError("amount must be non-negative")
    if base == quote:
        return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    try:
        rate = rates.rate(base, quote)
    except LookupError as err:
        raise UnsupportedCurrency(f"{base}->{quote}") from err
    if rate <= 0:
        raise UnsupportedCurrency(f"{base}->{quote}")
    return (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
```

In production the rate source is an HTTP client for a third-party rates API; you don't need to write it.
