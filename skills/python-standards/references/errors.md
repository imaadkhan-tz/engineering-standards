# Errors: Python specifics

Last verified: 2026-11-28. Assumes Python 3.12–3.15, ruff 0.17.

The principles (catch narrowly, never return a plausible value, chain the cause, classify by
retryability, log once) are in the `handling-errors` skill, ERR-1 to ERR-10. This file holds only what
is specific to Python.

## Contents
- PY-10 Never catch `BaseException`; let cancellation and interrupts through; use `except*` for task groups
- PY-28 Add context with `add_note()` or a chained domain error; `from None` only to drop a sensitive cause
- Notes: `contextlib.suppress`, 3.14 syntax changes, `TRY` rules worth knowing

---

### PY-10 · MUST · Never catch `BaseException` or swallow `CancelledError`/`KeyboardInterrupt`; handle task-group failures with `except*`
**Why:** Since 3.8, `asyncio.CancelledError` is a `BaseException`, so `except Exception` already lets
it through. Code that "fixes" a missed error by widening to `except BaseException:` (or a bare
`except:`) swallows cancellation: timeouts stop working, `TaskGroup` cannot cancel siblings, and
graceful shutdown hangs until the orchestrator kills the process. The second trap is the reverse:
an exception raised inside `async with asyncio.TaskGroup()` arrives wrapped in an `ExceptionGroup`,
so `except ValueError:` around the group never matches and the error escapes to the generic handler.

**Bad / good:**
```python
# Bad: swallows cancellation; the timeout around this call can never fire
try:
    await fetch_prices()
except BaseException:
    log.exception("price fetch failed")

# Bad: never matches; the child's ValueError arrives as ExceptionGroup([ValueError(...)])
try:
    async with asyncio.TaskGroup() as tg:
        tg.create_task(sync_inventory())
except ValueError:
    ...

# Good
try:
    async with asyncio.TaskGroup() as tg:
        tg.create_task(sync_inventory())
        tg.create_task(sync_prices())
except* InventoryUnavailable as group:
    for err in group.exceptions:
        metrics.inventory_unavailable.inc()
    raise                                  # re-raise unless the group is fully handled
```
If cleanup must run on cancellation, use `try`/`finally`, or catch `CancelledError`, clean up and
re-raise it. `asyncio.shield` is for a step that must finish (committing an already-charged
payment), not for silencing cancellation.

**Enforced by:** ruff `E722` (bare `except`), `BLE001` (blind `except Exception`/`BaseException`),
`S110` (`try`-`except`-`pass`); `ASYNC` rules for async misuse. Catching `ValueError` around a
`TaskGroup` is review.

**Doesn't apply when:** you are the outermost boundary of a process or worker (the `main()` that
logs and exits non-zero, a job runner that records the crash). Catch `BaseException` there, record it,
and re-raise or exit; never continue.

**Source:** asyncio exceptions (`CancelledError` is a `BaseException` subclass since 3.8),
https://docs.python.org/3/library/asyncio-exceptions.html ; task groups and `except*`,
https://docs.python.org/3/library/asyncio-task.html#task-groups ; PEP 654,
https://peps.python.org/pep-0654/

---

### PY-28 · SHOULD · Add context with `add_note()` or a chained domain error; use `from None` only to drop a sensitive cause
**Why:** Agents wrap exceptions to "add context" and lose the original type, so callers that branch on
`IntegrityError` or `TimeoutException` stop matching. `raise X from None` is used to "clean up" tracebacks
and deletes the only evidence of what failed. The one legitimate use is the opposite case: the cause
carries a secret (a connection string, a token in a URL, a decrypted payload) that must not reach a
log or a client.

**Bad / good:**
```python
# Bad: original type and message gone
except httpx.HTTPStatusError as err:
    raise Exception(f"call failed: {err}")

# Good: keep the type, add context (3.11+); the note prints with the traceback
except httpx.HTTPStatusError as err:
    err.add_note(f"while syncing order {order_id} to fulfilment")
    raise

# Good: translate to a domain error, chained
except httpx.TimeoutException as err:
    raise FulfilmentUnavailable(order_id) from err

# Good, and the only reason for `from None`: the parser's message embeds the raw token
except ValueError:
    log.error("vault token rejected", extra={"correlation_id": cid})   # no exc_info: it would log the token
    raise AuthBackendError(cid) from None
```

**Enforced by:** ruff `B904` (raise without `from` inside `except`), `TRY002` (raising bare
`Exception`), `TRY201`/`TRY203` (verbose or useless re-raise); `from None` is review.

**Doesn't apply when:** you are at a trust boundary that maps errors to a response; there, the
handler logs the full chain and returns a problem-details body with no internals (see
`fastapi-pydantic.md`).

**Source:** PEP 3134 (chaining), https://peps.python.org/pep-3134/ ; PEP 678 (`add_note`),
https://peps.python.org/pep-0678/ ; PEP 409 (`from None`), https://peps.python.org/pep-0409/

---

## Notes

**`contextlib.suppress` is an `except: pass` in disguise.** `with suppress(Exception):` swallows
exactly like `try`/`except Exception`/`pass`, but ruff's `BLE001` and `S110` do not flag it (checked on
ruff 0.17.6). Ruff's own `SIM105` suggests rewriting `try`/`except`/`pass` into `suppress(...)`; apply
that fix only when the exception type is narrow and named (`suppress(FileNotFoundError)`), never to a
broad catch.

**3.14 syntax.**
- PEP 758 allows `except ValueError, TypeError:` without parentheses, only when there is no `as`
  clause; `except (ValueError, TypeError) as err:` still needs them. Use the short form only if the
  floor is 3.14; it is a syntax error before that.
- PEP 765 makes `return`, `break` or `continue` inside `finally` a `SyntaxWarning`, because they
  silently discard the in-flight exception. Ruff `B012` catches it on every version; with
  `filterwarnings = error`, tests fail on it too.

**`TRY` rules worth knowing.** `TRY300` (move the success path to `else:` so the `try` guards only the
risky call), `TRY301` (raising inside your own `try` and catching it two lines later is control flow
by exception), `TRY400` (`log.error` inside `except` loses the traceback; use `log.exception` once,
at the boundary that handles it, per ERR-7).
