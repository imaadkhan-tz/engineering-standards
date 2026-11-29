# Python asyncio patterns

Last verified: 2026-11-29. Assumes Python 3.12+ (3.15 current), httpx 0.28+, SQLAlchemy 2.x async, FastAPI
on uvicorn, ruff 0.16+.

## Contents
- Picking the concurrency model
- One client per process, created in the lifespan
- TaskGroup and error handling
- Timeouts and cancellation
- Bounded fan-out: semaphore or worker pool
- Bounded producer/consumer queues
- Offloading: to_thread and process pools
- Sync and async boundaries
- Graceful shutdown of your own tasks
- Free-threaded Python: status
- Debugging a stuck or slow loop

## Picking the concurrency model

| Work | Use | Not |
|---|---|---|
| Many network or DB waits | asyncio with async clients | threads per request |
| A blocking library you can't replace | `asyncio.to_thread` (bounded) or a sync `def` endpoint | calling it inside `async def` |
| CPU-bound (parsing, image work, embeddings locally) | a process pool, or a separate worker service | the event loop; threads on the GIL build |
| Background jobs that must survive a restart | a durable queue and a worker | `create_task`, FastAPI `BackgroundTasks` |

The GIL is still the default in 3.15. CPU-bound threads don't run in parallel on the default build.

## One client per process, created in the lifespan

Creating `httpx.AsyncClient()` per request throws away the connection pool: every call pays DNS, TCP and TLS,
and under load you run out of ephemeral ports. Create one client per dependency at startup and close it at
shutdown.

```python
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    async with (
        httpx.AsyncClient(base_url=settings.pricing_url, timeout=PRICING_TIMEOUT,
                          limits=httpx.Limits(max_connections=50, max_keepalive_connections=20)) as pricing,
    ):
        app.state.pricing = pricing
        yield

def get_pricing(request: Request) -> httpx.AsyncClient:
    return request.app.state.pricing
```
The same applies to database engines (one `create_async_engine` per process), Redis clients and SDK clients.
Never create them at import time: import-time side effects break tests and forked workers.

## TaskGroup and error handling

```python
async def load_dashboard(user_id: UserId) -> Dashboard:
    async with asyncio.TaskGroup() as tg:
        profile = tg.create_task(profiles.get(user_id))
        orders = tg.create_task(orders_api.recent(user_id))
        alerts = tg.create_task(alerts_api.active(user_id))
    return Dashboard(profile.result(), orders.result(), alerts.result())
```
- If any child raises, the others are cancelled and the group raises an `ExceptionGroup`. Handle specific
  failures with `except* DependencyUnavailable:`.
- If partial results are acceptable (show the dashboard without alerts), catch inside that child and return
  an explicit "unavailable" value, counted in metrics (ERR-9). Don't use `gather(return_exceptions=True)` and
  forget to inspect.
- 3.15 adds `TaskGroup.cancel()` to stop a group from inside without raising.
- If you must use `gather` (pre-3.11 code), know that without `return_exceptions=True` the first exception
  propagates while the other awaitables keep running, unobserved.

## Timeouts and cancellation

```python
async with asyncio.timeout(2.0):
    data = await client.get("/slow")
```
- `asyncio.timeout()` cancels the inner work and raises `TimeoutError` at the `async with`. Use
  `asyncio.timeout_at(loop.time() + remaining)` to apply an absolute deadline passed down from the caller.
- Catch `TimeoutError` outside the block, not `CancelledError` inside it.
- Never write `except asyncio.CancelledError: pass`. Clean up in `finally`; if you must catch, re-raise.
- `except Exception` does not catch `CancelledError` (it derives from `BaseException` since 3.8); `except
  BaseException` does, so don't write that either without re-raising.
- `asyncio.shield(coro)` protects a must-finish step from the caller's cancellation; the outer await still
  raises. Give the shielded step its own timeout and keep a reference to it.
- Code that catches a cancellation and decides not to propagate it (a supervisor) must call
  `task.uncancel()` so structured-concurrency primitives keep working.

## Bounded fan-out: semaphore or worker pool

Semaphore, for a moderate number of items:
```python
async def fetch_all(urls: Sequence[str], *, limit: int = 16) -> list[bytes]:
    sem = asyncio.Semaphore(limit)

    async def one(url: str) -> bytes:
        async with sem:
            async with asyncio.timeout(5):
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.content

    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(one(u)) for u in urls]
    return [t.result() for t in tasks]
```
Worker pool, for large or streaming inputs (constant memory, natural backpressure):
```python
async def process_stream(items: AsyncIterator[Item], *, workers: int = 16) -> None:
    queue: asyncio.Queue[Item] = asyncio.Queue(maxsize=workers * 2)

    async def worker() -> None:
        while True:
            try:
                item = await queue.get()
            except asyncio.QueueShutDown:
                return
            try:
                await handle(item)
            finally:
                queue.task_done()

    async with asyncio.TaskGroup() as tg:
        for _ in range(workers):
            tg.create_task(worker())
        async for item in items:
            await queue.put(item)        # blocks when workers fall behind
        await queue.join()
        queue.shutdown()                 # 3.13+: workers' get() raises QueueShutDown and they exit
```
On 3.12, replace `queue.shutdown()` with cancelling the worker tasks after `join()`.

## Bounded producer/consumer queues

- `asyncio.Queue(maxsize=N)` always. `put` waits when full (backpressure); `put_nowait` raises `QueueFull`
  (shed load, REL-3).
- `Queue.shutdown()` (3.13+) closes a queue cleanly for shutdown; `shutdown(immediate=True)` drops pending items.
- An in-memory queue loses everything on restart. Anything that must survive goes to a durable broker.

## Offloading: to_thread and process pools

- `await asyncio.to_thread(fn, *args)` runs a blocking function in the default thread pool. The pool is small
  (`min(32, cpu + 4)`), so bound the number of concurrent offloads with a semaphore when they are slow, or the
  pool queue becomes an unbounded queue.
- CPU-bound work: `loop.run_in_executor(process_pool, fn, *args)` with a `ProcessPoolExecutor` created once in
  the lifespan. Arguments and results are pickled; send ids or paths, not large objects.
- Create it with `mp_context=multiprocessing.get_context("forkserver")` (`"spawn"` on Windows). On Linux,
  Python 3.12 and 3.13 default to `fork`, which can deadlock a child forked while another thread holds a
  lock (the loop's default executor after one `to_thread`, an exporter thread), and print "This process is
  multi-threaded, use of fork() may lead to deadlocks" when they fork with threads running. 3.14 made
  `forkserver` the Linux default.
- Context variables (request ids, structlog context) propagate into `to_thread`, but not into processes.

## Sync and async boundaries

- Never call `asyncio.run()` or `loop.run_until_complete()` from code that may already be running in a loop
  (a FastAPI handler, a Jupyter cell, a library called from async code). It raises or, with patched loops,
  deadlocks. Make the call chain async instead.
- Don't write "sync wrappers" that spin a new loop per call around async clients; expose the async API, or use
  the library's sync client in sync code.
- From a worker thread that must call into the loop: `asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=...)`.
- SQLAlchemy async: set `lazy="raise"` on relationships so implicit lazy loads (which would do sync I/O) fail
  loudly; load what you need with `selectinload`.

## Graceful shutdown of your own tasks

Uvicorn drains HTTP requests; tasks you started are yours to stop (REL-13).
```python
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    stop = asyncio.Event()
    consumer = asyncio.create_task(run_consumer(stop), name="consumer")   # stored: has an owner
    try:
        yield
    finally:
        stop.set()                                   # stop taking new messages
        try:
            # uvicorn's HTTP drain runs before this: drain + this wait + preStop < grace period (REL-13)
            async with asyncio.timeout(10):
                await consumer
        except TimeoutError:
            consumer.cancel()                        # last resort; the message will be redelivered
            with contextlib.suppress(asyncio.CancelledError):
                await consumer
```
In a standalone worker, use `asyncio.Runner` or `asyncio.run(main())` and install
`loop.add_signal_handler(signal.SIGTERM, stop.set)` inside `main`.

## Free-threaded Python: status

- PEP 779 made the free-threaded build officially supported in 3.14. It is not the default; the GIL build is
  still the default in 3.15. Single-threaded code runs roughly 5-10% slower on the free-threaded build.
- Don't design a service around free-threading unless every C extension you depend on supports it (otherwise
  the GIL is re-enabled at import, with a warning) and you've measured a win.
- Code that relied on the GIL for "atomic enough" updates to shared dicts and counters was already wrong for
  async and for multi-step updates; on the free-threaded build more of it breaks. Guard shared state (CONC-4).

## Debugging a stuck or slow loop

- `PYTHONASYNCIODEBUG=1` (or `asyncio.run(main(), debug=True)`): logs callbacks slower than
  `loop.slow_callback_duration` (100 ms default), never-awaited coroutines, and non-threadsafe calls.
- `python -m asyncio ps PID` and `python -m asyncio pstree PID` (3.14+): list a running process's tasks and
  what each is awaiting, without restarting it.
- `python -m profiling.sampling run --async-aware ...` (3.15+): sampling profiles that reconstruct stacks across
  awaits; `dump --async-aware` snapshots every task in a hung process.
- `py-spy dump --pid PID` works on any version and shows where every thread is.

Sources: Python docs, "Coroutines and Tasks", https://docs.python.org/3/library/asyncio-task.html ; "Developing
with asyncio", https://docs.python.org/3/library/asyncio-dev.html ; "Queues",
https://docs.python.org/3/library/asyncio-queue.html ; What's New in 3.14 (asyncio introspection, PEP 779),
https://docs.python.org/3.14/whatsnew/3.14.html ; What's New in 3.15, https://docs.python.org/3.15/whatsnew/3.15.html ;
Root, "asyncio: We Did It Wrong", https://www.roguelynn.com/words/asyncio-we-did-it-wrong/ ; FastAPI, "Lifespan
Events", https://fastapi.tiangolo.com/advanced/events/
