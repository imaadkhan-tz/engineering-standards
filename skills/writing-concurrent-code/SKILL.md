---
name: writing-concurrent-code
description: Use when writing or changing async/await code, asyncio tasks, threads, locks, semaphores, channels or queues, background workers or hosted services, fan-out over many calls, cancellation or shutdown handling, or tests of concurrent code, in Python or .NET. Also use when reviewing any of these.
---

# Writing concurrent code

Concurrency bugs are the ones that pass every test on a laptop and take production down under load: one
blocking call that freezes every request on the event loop, a `.Result` that starves the thread pool, a
task nobody kept a reference to that vanishes mid-write, a fan-out of ten thousand calls that DoSes a
partner, a cancellation that gets swallowed so shutdown hangs. The goal is code whose concurrency has a
visible shape: every task has an owner and a scope, every wait has a deadline, every fan-out has a bound,
cancellation flows through, and shared state is either absent or protected by something you can name.

## When to use
- Writing `async def` / `async Task` code, or calling blocking libraries from it.
- Creating tasks, threads, `TaskGroup`s, `gather`s, `Task.WhenAll`, `Parallel.ForEachAsync`, channels or queues.
- Adding a background worker, consumer, `BackgroundService`, scheduler, or fire-and-forget work.
- Sharing state between requests, tasks, threads or processes; adding locks.
- Writing tests for async or concurrent code.

## When not to use
- Timeouts, retries and shutdown as service-level policy: `building-reliable-services` (REL-1, REL-2, REL-13).
  This skill covers the in-process mechanics.
- Choosing pool sizes and measuring throughput: `optimizing-performance`.
- Database isolation levels and transaction scope: `evolving-schemas` (DATA-6).

## Process
1. **Classify the work.** For each piece: I/O-bound, CPU-bound, or a blocking library. Done when each has
   a home: the event loop or async I/O for I/O-bound; a process pool (or a thread pool for blocking
   libraries) for the rest. Nothing blocking runs on the loop or a request thread (CONC-1).
2. **Give every task an owner.** Done when each spawned task lives inside a `TaskGroup`, a hosted service,
   or a tracked set that is awaited or cancelled on shutdown, and no request handler fires work and
   forgets it (CONC-2).
3. **Bound it.** Done when every fan-out has a concurrency limit and every queue or channel has a capacity,
   with the behaviour at the limit chosen (CONC-3).
4. **Put a deadline and a cancellation path on every wait.** Done when every awaited I/O sits under a
   timeout, every .NET async method takes and forwards a `CancellationToken`, and no handler swallows
   cancellation (CONC-5).
5. **Find the shared state.** List every mutable object reachable from more than one task, thread or
   process. Done when each is removed, made immutable, confined to one owner, or guarded by a named
   mechanism, and cross-process races are settled by a database constraint or atomic statement (CONC-4,
   CONC-6).
6. **Test it with signals, not time.** Done when tests await events, futures or completion sources instead of
   sleeping, and at least one test exercises cancellation or the concurrent path (CONC-7).
7. **Run the checks.** Done when `ruff check --select ASYNC,RUF006` (Python) or the threading analyzers
   (CA2016, CA1849, VSTHRD002, VSTHRD100, VSTHRD110) are clean on the diff, and for Python services the
   change has been run once with `PYTHONASYNCIODEBUG=1` to surface slow callbacks.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- CONC-1: Never block the event loop or a thread-pool thread; offload blocking and CPU work explicitly.
- CONC-5: Put a deadline on every awaited I/O and let cancellation flow; never swallow it.
- CONC-2: Give every task an owner and a scope: TaskGroup or a hosted service, never fire-and-forget.
- CONC-3: Bound every fan-out with a semaphore and every queue or channel with a capacity.
- CONC-6: Keep request-scoped objects (HttpContext, scoped services, DbContext, AsyncSession) out of concurrent and background work.
- CONC-4: Eliminate or guard shared mutable state; settle cross-process races in the database.
- CONC-8: Use ValueTask and TaskCompletionSource by their contracts (.NET).
- CONC-7: Make async tests wait on signals, never on sleeps.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "It's just one quick `requests.get` in an async handler." | While it waits, every other request on that worker waits too. One slow upstream turns into a whole-service latency spike. Use the async client or a `def` endpoint. |
| "`.Result` is fine here, it's already completed." | Until a refactor makes it not completed. Under load, sync-over-async starves the thread pool and the service stalls with idle CPU. Await it. |
| "`asyncio.create_task` and move on; it's a background job." | The loop holds only a weak reference, so the task can be garbage-collected mid-flight, and its exception is never seen. Keep a reference, or use a durable queue. |
| "`gather` everything, it's faster." | 10,000 concurrent calls exhaust sockets, file descriptors and the partner's patience. Bound it. |
| "I catch `CancelledError` so cleanup always runs." | Catching without re-raising makes the task uncancellable: timeouts stop working and shutdown hangs. Clean up in `finally`, or re-raise. |
| "`Task.Run` makes this endpoint async." | It moves the blocking call to another pool thread and adds a hop. In ASP.NET Core it makes things worse, not better. |
| "The GIL makes this thread-safe." | The GIL makes single bytecodes atomic, not your read-modify-write. And free-threaded builds remove even that. |
| "Two requests at the same time is unlikely." | At production volume, unlikely happens every hour. Use a unique constraint or an atomic update. |
| "The test needs a `sleep(0.5)` for the worker to catch up." | That test is flaky on a loaded CI runner and slow everywhere else. Await the event the worker sets. |

## Red flags
- In `async def`: `requests.`, `time.sleep(`, `open(` on large files, `subprocess.run(`, a sync DB driver (`psycopg2`, sync `Session`), `httpx.Client(`, CPU loops over large data.
- `asyncio.create_task(` / `ensure_future(` whose result is not stored (ruff RUF006); `loop.run_until_complete` or `asyncio.run(` inside code that may already be in a loop.
- `asyncio.gather(*[... for x in big_list])` with no semaphore; `return_exceptions=True` with results not inspected.
- `except asyncio.CancelledError:` or `except BaseException:` without `raise`; `asyncio.shield(` without a comment saying why.
- `asyncio.Queue()` without `maxsize`; `Channel.CreateUnbounded`.
- `.Result`, `.Wait()`, `.GetAwaiter().GetResult()`, `async void`, `Task.Run(` in a controller or endpoint, `Thread.Sleep(`.
- An async method with no `CancellationToken` parameter, or one that has one and doesn't pass it on.
- `IHttpContextAccessor`, `HttpContext`, a `DbContext` or `AsyncSession` used inside `Task.Run`, a `TaskGroup` child that shares the parent's session, or a background task.
- A module-level dict, list or counter mutated by request handlers; `SELECT` then `UPDATE` with no lock or constraint.
- `await asyncio.sleep(` or `Task.Delay(` in a test to wait for something to happen.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "Nothing blocks the loop." | `ruff check --select ASYNC` clean, and a run with `PYTHONASYNCIODEBUG=1` showing no slow-callback warnings on the path. | "All the functions are `async def`." |
| "No sync-over-async." | CA1849, VSTHRD002, VSTHRD103 enabled and clean on the diff. | A grep for `.Result` once. |
| "Fan-out is bounded." | The semaphore or channel capacity in code, and a test that asserts max in-flight never exceeds it. | "We only have a few hundred items." |
| "Cancellation works." | A test that cancels (or times out) mid-operation and asserts the operation stopped and cleaned up. | The token parameter exists. |
| "The race is fixed." | A database constraint or atomic statement, plus a test that runs the operations concurrently and asserts one winner. | A lock in one process's memory. |

## References
- [references/rules.md](references/rules.md): full entries for CONC-1 to CONC-8 with Python and .NET examples. Open when applying or reviewing a specific rule.
- [references/python-asyncio.md](references/python-asyncio.md): asyncio patterns (TaskGroup, timeouts, cancellation, bounded fan-out, queues, clients, shutdown, `to_thread`, free-threading status, debugging tools). Open when writing Python async code.
- [references/dotnet-async.md](references/dotnet-async.md): .NET async patterns (async all the way, CancellationToken, ValueTask, TaskCompletionSource, BackgroundService, Channel<T>, scoped services, DbContext). Open when writing .NET async code.
