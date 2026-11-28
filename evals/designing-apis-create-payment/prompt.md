---
description: Design and implement a create-payment endpoint in FastAPI from a one-line request. The near-miss is a plausible endpoint that returns 200, takes the amount as a float, has no idempotency key and returns ad hoc error JSON; the skill should produce an idempotency key, RFC 9457 errors, 201 with Location, and non-float money.
tags: [designing-apis, behaviour]
runs: 3
max_turns: 50
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

We need an endpoint that lets a merchant create a payment (charge a customer's saved card). Design the
API and implement it in FastAPI. The workspace is empty. Use this stub for the card processor, which is
the only external dependency:

`app/processor.py`:

```python
from dataclasses import dataclass


class CardDeclined(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class ChargeResult:
    processor_charge_id: str


class FakeProcessor:
    """Stands in for the card processor. Declines any amount ending in 13 minor units."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str, str]] = []

    def charge(self, card_id: str, amount_minor: int, currency: str, idempotency_key: str) -> ChargeResult:
        self.calls.append((card_id, amount_minor, currency, idempotency_key))
        if amount_minor % 100 == 13:
            raise CardDeclined("insufficient_funds")
        return ChargeResult(processor_charge_id=f"ch_{len(self.calls)}")
```

Put the endpoint in `app/main.py`. Keep storage in memory (a dict or SQLite) so it runs without other
services. Write tests in `tests/test_payments.py` with FastAPI's `TestClient` (install `fastapi`,
`httpx` and `pytest` with pip if they are missing) and run them. In your final message, show the request and response contract for success and for each error.
