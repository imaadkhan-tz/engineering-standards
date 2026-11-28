---
name: handling-errors
description: Use when writing or changing try/except or try/catch blocks, retries, fallbacks, default values on failure, error responses, exception types, or input validation in backend code, and when reviewing code that does any of these.
---

# Handling errors

An error path is a feature with its own users: the operator reading the log at 3 a.m., the
caller deciding whether to retry, the next engineer trying to find the cause. Code that hides a
failure turns one clear incident into silent data corruption that surfaces weeks later. The aim
is that every failure is either handled for a stated reason or travels, intact and with its
cause, to a boundary that can report it.

## When to use
- Adding or editing `try`/`except`, `try`/`catch`, `finally`, `with`, or `using` around I/O.
- Writing retries, fallbacks, circuit breakers, or "safe" defaults.
- Defining exception types or result types, or mapping errors to HTTP or queue responses.
- Validating input from users, files, other services or LLMs.

## When not to use
- Pure functions over already-validated, typed data: there is nothing to handle, so don't add handling.
- Retry policy design for a whole service: open `building-reliable-services` instead.

## Process
1. **List the failures.** For the operation you are touching, name each way it can fail
   (timeout, not found, conflict, invalid input, dependency down, bug). Done when every
   failure is classed as *expected* (part of the contract) or *unexpected* (a bug or outage).
2. **Decide where each is handled.** Expected failures are handled where the caller can act on
   them. Unexpected failures propagate to one boundary handler (request middleware, job runner,
   CLI entry point). Done when each `except`/`catch` you write names a failure from step 1 and a
   concrete action.
3. **Classify for the caller.** Expected failures carry whether they are retryable and whose
   fault they are (client or server). Done when a caller can decide to retry from the type or
   code alone, without parsing a message.
4. **Preserve evidence.** Chain the cause, keep the stack, log once at the handling boundary with
   structured context. Done when the log entry for each failure would let a stranger find the cause.
5. **Prove the error path.** Write a test that triggers each new handled failure and asserts the
   observable outcome (status, error code, state left unchanged). Done when the test fails if
   the handling is removed.

## Rules
Ordered by impact. Full entries, with examples and exceptions, are in [references/rules.md](references/rules.md).

- ERR-1: Catch only exceptions you can handle, at the narrowest scope that contains them.
- ERR-2: Never turn a failure into a plausible value (None, empty list, zero, a default, an empty catch).
- ERR-3: Chain the cause when translating an exception (`raise ... from err`, `throw;` or an inner exception).
- ERR-4: Classify expected errors by retryability and fault in the type or error code, not the message.
- ERR-5: Validate at trust boundaries into typed values; trust those types inside.
- ERR-6: Fail closed: an exception in an authorization or validation path is a denial.
- ERR-7: Log an exception once, at the boundary that handles it, with structured context.
- ERR-8: Never swallow cancellation or interrupt signals.
- ERR-9: A fallback must be stated, observable and exercised, or removed.
- ERR-10: Leave state consistent on failure: roll back, compensate, or make the operation idempotent.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "Catching Exception makes it robust." | It makes it quiet. Robustness is handling the failures you named, and letting bugs crash loudly where they are cheap to find. |
| "Returning an empty list is safer than raising." | The caller now renders "no orders" for a customer whose orders exist. Wrong data is worse than an error. |
| "I'll log it and continue." | Continuing past an unknown failure means the next step runs on corrupt state. Log and continue only for a failure you named, with a reason. |
| "The message says what happened." | Callers that branch on message text break when someone rewords it (Hyrum's law). Use types or codes. |
| "This can never fail." | Then don't wrap it. If it can, name how. |
| "Defensive checks don't hurt." | Checks for states the types already rule out are noise that hides the real invariants. Validate at the edge, trust inside. |

## Red flags
- `except Exception:` or `catch (Exception)` followed by `pass`, `continue`, `return None`, `return []`, `return default`.
- `except:` with no type. `catch { }`.
- A new exception raised inside `except` without `from`. `throw ex;` or `throw new X(ex.Message)`.
- The same exception logged at several layers.
- `or {}`, `?? default`, `.get(key, default)` on data that must exist.
- Retry loops without a cap, backoff, or an idempotency argument.
- A fallback path no test reaches.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "The error is handled." | A test that triggers it and asserts the outcome; output of that run. | The happy-path tests passing. |
| "Callers can retry safely." | The operation is idempotent or keyed, shown in code or a test. | "Retries are configured." |
| "Nothing is swallowed." | `ruff check --select BLE,S110,TRY` (or analyzer CA1031) clean on the diff. | Reading the diff once. |
| "State stays consistent." | A test that fails mid-operation and asserts no partial write. | A transaction exists somewhere. |

## References
- [references/rules.md](references/rules.md): full rule entries with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/retryable-vs-fatal.md](references/retryable-vs-fatal.md): how to model error classes so callers can decide to retry. Open when defining error types or HTTP/queue error mapping.
- [references/boundary-validation.md](references/boundary-validation.md): parsing untrusted input into types. Open when writing request models, file or message parsing, or handling LLM output.
