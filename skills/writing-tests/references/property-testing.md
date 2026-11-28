# Property testing

Last verified: 2026-11-28. Assumes Hypothesis 6.x (Python 3.12+), FsCheck 3.x with `FsCheck.Xunit.v3` (.NET 10, xUnit v3).

## Contents
- When a property test pays
- Properties that find bugs
- Hypothesis patterns
- Stateful testing
- FsCheck patterns
- CI settings
- Pitfalls

## When a property test pays

Write one when the input space is large and a rule holds for all of it: parsers and serializers, money and
date arithmetic, sorting and deduplication, permission evaluation, state machines, anything with a reference
implementation to compare against. Skip it for small fixed mappings, where a parametrized table is clearer.

## Properties that find bugs

| Property | Shape | Typical bug found |
|---|---|---|
| Round-trip | `decode(encode(x)) == x` | Lost precision, timezone dropped, unicode mangled, optional field lost |
| Invariant | `sum(split(a, n)) == a` | Pennies lost in rounding, off-by-one in allocation |
| Idempotence | `f(f(x)) == f(x)` | Normalisation that keeps changing input; double-applied migration |
| Oracle | `fast(x) == simple_reference(x)` | Optimised path diverging on edge cases |
| Metamorphic | `search(q, filter=A∪B) ⊇ search(q, filter=A)` | Filters and queries that are wrong in ways no single expected value shows |
| No crash | `parse(arbitrary_bytes)` raises only `ParseError` | Unhandled `IndexError`, `UnicodeDecodeError`, recursion depth on hostile input |
| Commutativity / order independence | `merge(a, b) == merge(b, a)` | Order-dependent reducers, last-write-wins surprises |

The property must not restate the implementation (TST-3). "Total equals the sum of line prices times quantities"
written with the same loop as the code is a tautology with random inputs.

## Hypothesis patterns

```python
from hypothesis import example, given, strategies as st

money = st.decimals(min_value="0.00", max_value="1000000.00", places=2, allow_nan=False, allow_infinity=False)

@given(amount=money, parts=st.integers(min_value=1, max_value=50))
def test_allocation_preserves_total_and_is_fair(amount: Decimal, parts: int) -> None:
    shares = allocate(amount, parts)
    assert len(shares) == parts
    assert sum(shares) == amount
    assert max(shares) - min(shares) <= Decimal("0.01")

@given(st.text())
@example("")                         # pin edge cases and past failures explicitly
@example("́")                   # lone combining mark
def test_slug_is_idempotent(s: str) -> None:
    assert slugify(slugify(s)) == slugify(s)
```
- Build domain objects with `st.builds(Model, field=strategy)`; for Pydantic models, give strategies for
  constrained fields rather than relying on inference.
- Use `assume()` sparingly; if most generated inputs are discarded, write a narrower strategy instead.
- When Hypothesis finds a failure, keep the shrunk example as an `@example` (or a plain example test) so the
  regression is pinned even if the database is cleared.

## Stateful testing

For APIs with sequences of operations (a cart, an account, a cache), compare the system against a simple model:

```python
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

class CartMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.cart = Cart()
        self.model: dict[str, int] = {}

    @rule(sku=st.sampled_from(["A", "B", "C"]), qty=st.integers(1, 5))
    def add(self, sku: str, qty: int) -> None:
        self.cart.add(sku, qty)
        self.model[sku] = self.model.get(sku, 0) + qty

    @rule(sku=st.sampled_from(["A", "B", "C"]))
    def remove(self, sku: str) -> None:
        self.cart.remove(sku)
        self.model.pop(sku, None)

    @invariant()
    def matches_model(self) -> None:
        assert self.cart.quantities() == self.model

TestCart = CartMachine.TestCase
```

## FsCheck patterns

```csharp
using FsCheck;
using FsCheck.Fluent;
using FsCheck.Xunit;

public class AllocationProperties
{
    [Property]
    public bool Allocation_preserves_total(PositiveInt cents, PositiveInt parts)
    {
        var amount = cents.Get / 100m;
        var shares = Allocator.Allocate(amount, Math.Min(parts.Get, 50));
        return shares.Sum() == amount;
    }

    [Property]
    public Property Json_round_trip_preserves_order() =>
        Prop.ForAll(OrderArbitraries.Orders(), order =>
            JsonSerializer.Deserialize<Order>(JsonSerializer.Serialize(order)) == order);
}
```
Use the `FsCheck.Xunit.v3` package with xUnit v3 (`FsCheck.Xunit` targets xUnit v2). Record-type equality makes
round-trip properties short; for classes, compare the fields that matter.

## CI settings

```python
# conftest.py
import os

from hypothesis import HealthCheck, settings

settings.register_profile("ci", max_examples=500, deadline=None, print_blob=True,
                          suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("dev", max_examples=100)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "dev"))
```
- `deadline=None` in CI avoids flaky deadline failures on slow runners; keep the default locally to catch slow
  paths.
- `print_blob=True` prints a reproduction blob for failures (`@reproduce_failure`).
- Persist the example database (`.hypothesis/`) between CI runs with the cache action if you want failures to be
  replayed first; never commit it.
- Property tests are deterministic per seed but explore different inputs across runs. A property that fails
  once in CI is a real bug found, not flakiness: reproduce it from the printed example.

## Pitfalls
- Strategies that never generate the interesting cases (`st.integers()` without bounds near your limits; text
  without unicode). Add `@example` for the boundaries you care about.
- Floating-point equality in properties. Use `Decimal` for money; for floats, compare with a tolerance that has
  a reason.
- Properties so weak they always pass (`len(result) >= 0`). Check that the property fails against a deliberately
  broken implementation once.
- Slow strategies building whole object graphs for every example. Generate the minimum the property needs.

**Sources:** Hypothesis documentation, https://hypothesis.readthedocs.io/ ; Hypothesis, "What is property based
testing?", https://hypothesis.works/articles/what-is-property-based-testing/ ; FsCheck documentation,
https://fscheck.github.io/FsCheck/ ; `FsCheck.Xunit.v3` on NuGet, https://www.nuget.org/packages/FsCheck.Xunit.v3/ ;
Trail of Bits, `property-based-testing` plugin (paraphrased), https://github.com/trailofbits/skills
