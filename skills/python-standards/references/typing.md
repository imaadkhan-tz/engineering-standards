# Typing

Last verified: 2026-11-28. Assumes Python 3.12–3.15, pyright 1.1.414 (the gate), mypy 2.4 (accepted),
ty 0.0.x (beta), Pyrefly 1.5.

## Contents
- PY-7 pyright strict is the gate; no implicit `Any`; every suppression names a rule and a reason
- PY-24 Make illegal states unrepresentable: `NewType` IDs, `Literal`/`StrEnum`, exhaustive `match`
- PY-25 Write types for the floor version: PEP 695, `X | None`, `@override`, `@deprecated`
- Notes: choosing the checker, `Protocol` at seams, `TypeIs`, `TypedDict`, `py.typed`, 3.14 annotations

---

### PY-7 · MUST · Pass pyright strict on changed code; no implicit `Any`; every suppression names a rule and a reason
**Why:** Non-strict checking accepts unannotated functions and unknown library types, so `Any` spreads
silently and the checker passes code it never checked. A bare `# type: ignore` hides every future
error on that line, including the bug introduced next month. Pyright has a trap of its own: it treats
`# type: ignore[anything]` as a blanket suppression, ignoring the code in brackets (checked on
pyright 1.1.414), so a "scoped" ignore that looks reviewed is not.

**Bad / good:**
```python
# Bad
def load(raw):                                  # implicit Any in and out
    return json.loads(raw)["items"]

client.send(payload)  # type: ignore             # suppresses everything, forever

# Good
def load(raw: bytes) -> list[Item]:
    return ItemList.model_validate_json(raw).items   # parse at the boundary; typed from here on

client.send(payload)  # pyright: ignore[reportArgumentType]  # SDK stub types payload as dict; fixed upstream in 4.2
```
Prefer `object` over `Any` for "accepts anything": `object` forces narrowing before use, `Any` turns
checking off. Use `cast()` only after a check the checker cannot see, with a comment saying what the
check was.

**Enforced by:** pyright `typeCheckingMode: "strict"` plus `reportUnnecessaryTypeIgnoreComment` and
`enableTypeIgnoreComments: false` (template `pyrightconfig.json`); ruff `PGH003` (blanket
`type: ignore`) for mypy projects; mypy `warn_unused_ignores` and `enable_error_code = ["ignore-without-code"]`.

**Doesn't apply when:** an untyped third-party library makes strict unworkable for one module. Add a
stub under `typings/` or wrap the library in a typed adapter; as a last resort, relax rules for that
module only (mypy `[[tool.mypy.overrides]]` with `ignore_missing_imports = true`), never globally.
Legacy code adopts strict path by path: new packages go in pyright's `strict` list from day one.

**Source:** pyright configuration, https://microsoft.github.io/pyright/#/configuration ; pyright
comments, https://microsoft.github.io/pyright/#/comments ; typing best practices,
https://typing.python.org/en/latest/reference/best_practices.html

---

### PY-24 · SHOULD · Make illegal states unrepresentable: `NewType` IDs, `Literal`/`StrEnum` for closed sets, exhaustive `match` with `assert_never`
**Why:** `def refund(order_id: int, customer_id: int)` accepts its arguments swapped and every test
with matching fixtures still passes. A `status: str` accepts `"shiped"`. An `if/elif` over an enum
silently does nothing for the member someone adds next quarter.

**Bad / good:**
```python
# Bad
def refund(order_id: int, customer_id: int, status: str) -> None: ...

# Good
from enum import StrEnum
from typing import NewType, assert_never

OrderId = NewType("OrderId", int)
CustomerId = NewType("CustomerId", int)

class OrderStatus(StrEnum):
    PENDING = "pending"
    SHIPPED = "shipped"
    CANCELLED = "cancelled"

def can_refund(status: OrderStatus) -> bool:
    match status:
        case OrderStatus.PENDING | OrderStatus.SHIPPED:
            return True
        case OrderStatus.CANCELLED:
            return False
        case _:
            assert_never(status)   # adding a member makes this a type error, not a silent fallthrough
```
`NewType` is free at runtime and only distinguishes at check time. When an ID needs validation or
behaviour (format checks, a prefix), use a frozen dataclass instead.

**Enforced by:** pyright strict (`reportMatchNotExhaustive` is on in strict mode); mypy
`enable_error_code = ["exhaustive-match"]`; review for bare `int`/`str` IDs in signatures.

**Doesn't apply when:** the set is open by design (values configured at runtime, third-party codes
you pass through). Model those as validated `str` and handle the unknown case explicitly.

**Source:** typing docs, `NewType` and `assert_never`, https://docs.python.org/3/library/typing.html ;
PEP 634 (structural pattern matching), https://peps.python.org/pep-0634/

---

### PY-25 · SHOULD · Write types for the floor version: PEP 695 generics, `X | None`, `@override`, `@deprecated`
**Why:** Generated code still imports `Optional`, `List` and `TypeVar` boilerplate from a decade of
training data. It works, but it reads as unreviewed and hides intent. `@override` turns a renamed base
method into a type error instead of a silently dead override; `@deprecated` makes the checker flag
every caller, which a docstring never does.

**Bad / good:**
```python
# Bad
from typing import Optional, List, TypeVar
T = TypeVar("T")
def first(xs: List[T]) -> Optional[T]: ...

# Good (3.12+)
from collections.abc import Sequence
from typing import override
from warnings import deprecated      # 3.13+; typing_extensions.deprecated on 3.12

def first[T](xs: Sequence[T]) -> T | None: ...
type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None

class PostgresOrders(OrderRepository):
    @override
    def get(self, order_id: OrderId) -> Order: ...

@deprecated("Use charge_v2(); removal after 2027-03-01")
def charge(order_id: OrderId) -> None: ...
```
Accept abstract types (`Sequence`, `Mapping`, `Iterable` from `collections.abc`) and return concrete
ones.

**Enforced by:** ruff `UP006`, `UP007`, `UP035`, `UP040`, `UP045`, `UP046`, `UP047` (driven by
`target-version`); pyright `reportImplicitOverride` (template turns it on) and `reportDeprecated`
(on in strict).

**Doesn't apply when:** the package supports a floor below 3.12. Write for that floor;
`typing_extensions` backports `override`, `deprecated` and `TypeIs`.

**Source:** PEP 695, https://peps.python.org/pep-0695/ ; PEP 698, https://peps.python.org/pep-0698/ ;
PEP 702, https://peps.python.org/pep-0702/

---

## Notes

**Choosing the checker.** One checker is the gate; running two with different opinions produces
suppressions that fight each other. Default to pyright strict: it is fast, it is what most editors
run, and its strict mode reports partially unknown types (`reportUnknownMemberType` and friends) that mypy's `--strict` does not. mypy strict is
an accepted gate for projects already on it, configured as:
```toml
[tool.mypy]
strict = true
warn_unreachable = true
enable_error_code = ["ignore-without-code", "redundant-expr", "truthy-bool", "possibly-undefined", "exhaustive-match", "deprecated", "explicit-override"]
plugins = ["pydantic.mypy"]

[[tool.mypy.overrides]]
module = ["some_untyped_lib.*"]      # one entry per untyped dependency, never a global switch
ignore_missing_imports = true
```
(`strict` already includes `warn_unused_ignores`.) Astral's ty is in beta and Meta's Pyrefly
reached 1.x; both are much faster and worth running in the editor, but neither is the default gate
until a project has checked that their verdicts match on its own code.

**`Protocol` at seams.** Dependencies you will fake in tests (repositories, clients, clocks) are typed
as small `Protocol`s owned by the code that uses them, not ABCs and not the concrete client. Structural
typing means the fake needs no inheritance and the domain never imports the SDK. Wiring through
FastAPI is PY-18 in `fastapi-pydantic.md`; when to introduce a seam at all is `designing-modules`.

**`TypeIs` over `TypeGuard`.** `TypeIs` (3.13, PEP 742) narrows in both branches and is what you want
for `is_x(value)` helpers; `TypeGuard` narrows only the true branch and only to the declared type.

**`TypedDict`.** For JSON-shaped data you cannot convert to a class (a third-party payload you pass
through). From 3.15, `class Payload(TypedDict, closed=True)` rejects unknown keys at check time
(PEP 728). If you control the shape, prefer a dataclass or a Pydantic model at the boundary.

**Libraries.** Ship `py.typed` (PEP 561); the typed public API is part of the semver contract.

**3.14 deferred annotations.** PEP 649/749 make annotations lazy by default, so `from __future__
import annotations` is unnecessary in code whose floor is 3.14; drop it there. The future import
turns every annotation into a string that runtime consumers (Pydantic, FastAPI, SQLAlchemy) must
re-resolve, while native deferred annotations are evaluated on access through `annotationlib`. Keep
the import while the floor is 3.12 or 3.13 if you rely on forward references.

**Don't over-type.** A signature a reviewer cannot read in one pass is worse than a slightly looser
one. Types are documentation first.
