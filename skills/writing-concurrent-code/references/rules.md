# Concurrency rules: full entries

Last verified: 2026-11-28. Assumes Python 3.12+ (3.15 current; GIL build), FastAPI with uvicorn,
SQLAlchemy 2.x async, .NET 10 with Microsoft.VisualStudio.Threading.Analyzers.

## Contents
- CONC-1 Never block the loop or the thread pool
- CONC-2 Every task has an owner and a scope
- CONC-3 Bounded fan-out and bounded queues
- CONC-4 Shared mutable state; cross-process races in the database
- CONC-5 Deadlines on every wait; cancellation flows
- CONC-6 Request-scoped objects stay in the request
- CONC-7 Async tests wait on signals
- CONC-8 ValueTask and TaskCompletionSource contracts

---

### CONC-1 · MUST · Never block the event loop or a thread-pool thread; offload blocking and CPU work explicitly
**Why:** An asyncio event loop runs one callback at a time. A 2-second `requests.get` inside `async def`
stalls every other request on that worker for 2 seconds, so one slow upstream shows up as latency on
unrelated endpoints. In .NET, blocking on async code (`.Result`, `.Wait()`) holds a thread-pool thread
while waiting for work that needs another thread-pool thread; under load the pool starves and throughput
collapses while CPU sits idle.

**Bad / good:**
```python
# Bad: blocks the loop for the whole call and the sleep.
@app.get("/quote/{sku}")
async def quote(sku: str) -> Quote:
    resp = requests.get(f"{PRICING}/price/{sku}")      # ASYNC210, S113
    time.sleep(0.2)                                     # ASYNC251
    return Quote.model_validate(resp.json())

# Good: a shared async client created in the lifespan, a timeout, no blocking calls.
@app.get("/quote/{sku}")
async def quote(sku: str, http: Annotated[httpx.AsyncClient, Depends(get_http)]) -> Quote:
    resp = await http.get(f"/price/{sku}", timeout=PRICING_TIMEOUT)
    resp.raise_for_status()
    return Quote.model_validate_json(resp.content)

# Good: a blocking library you cannot replace goes to a thread; CPU-heavy work goes to a process pool.
text = await asyncio.to_thread(extract_pdf_text, path)
```
If an endpoint must use a sync library throughout, declare it `def` (not `async def`): FastAPI runs it in a
thread pool. Mixing blocking calls into `async def` is the one wrong choice.
```csharp
// Bad
var order = _repo.GetAsync(id).Result;                  // VSTHRD002, CA1849
public async void Handle(Order o) { ... }               // VSTHRD100

// Good
var order = await _repo.GetAsync(id, ct);
```
**Enforced by:** ruff `ASYNC210` (blocking HTTP), `ASYNC212` (sync httpx client), `ASYNC220`/`ASYNC221`/
`ASYNC222` (subprocess), `ASYNC230` (blocking `open`), `ASYNC240` (blocking `pathlib` methods), `ASYNC250`
(`input`), `ASYNC251` (`time.sleep`); `PYTHONASYNCIODEBUG=1` reports slow callbacks at runtime.
.NET `CA1849`, `VSTHRD002`, `VSTHRD103`; BannedApiAnalyzers for `Thread.Sleep` and `Task.Wait`.

**Doesn't apply when:** a sub-millisecond call (reading a small local config file at startup, a dict lookup).
The cost is measured in what the call can do on a bad day, not on a good one.

**Source:** Python docs, "Developing with asyncio" (concurrency and multithreading, detecting blocking),
https://docs.python.org/3/library/asyncio-dev.html ; FastAPI, "Concurrency and async / await",
https://fastapi.tiangolo.com/async/ ; Fowler, AsyncGuidance,
https://github.com/davidfowl/AspNetCoreDiagnosticScenarios/blob/master/AsyncGuidance.md

---

### CONC-2 · MUST · Give every task an owner and a scope
**Why:** A task created with `asyncio.create_task` and not stored can be garbage-collected before it finishes,
because the loop holds only a weak reference; its exception is reported only as "Task exception was never
retrieved", if at all. Unscoped tasks outlive the request that started them, keep running after a client
disconnects, and are killed mid-write on shutdown. `gather` without care leaves siblings running after the
first failure. `async void` in .NET crashes the process on an unhandled exception.

**Bad / good:**
```python
# Bad: dangling task (RUF006); a failure is lost; nothing waits for it on shutdown.
asyncio.create_task(send_receipt(order))

# Bad: if one fetch fails, gather raises but the others keep running unobserved.
results = await asyncio.gather(*(fetch(u) for u in urls))

# Good: structured concurrency; a failure cancels the siblings and surfaces as an ExceptionGroup.
async with asyncio.TaskGroup() as tg:
    tasks = [tg.create_task(fetch(u)) for u in urls]
results = [t.result() for t in tasks]

# Good: work that must outlive the request goes to a durable queue (outbox, REL-8), not a loose task.
```
`gather(..., return_exceptions=True)` turns exceptions into return values; it is correct only if the next
line inspects every result. FastAPI `BackgroundTasks` run in the same process after the response and are
lost on restart; use them only for work that may be lost.
```csharp
// Bad: fire-and-forget from a request; exceptions are unobserved and HttpContext may be gone.
_ = Task.Run(() => SendReceiptAsync(order));
// Good: write to a bounded channel consumed by a BackgroundService (or a durable queue).
await _receipts.Writer.WriteAsync(new ReceiptJob(order.Id), ct);
```
**Enforced by:** ruff `RUF006` (dangling task); .NET `VSTHRD100` (`async void`), `VSTHRD110` (unobserved
task result), `CA2012`.

**Doesn't apply when:** a supervisor task started in the lifespan that is stored, monitored and cancelled at
shutdown. That has an owner.

**Source:** Python docs, `asyncio.create_task` (keep a reference) and `TaskGroup`,
https://docs.python.org/3/library/asyncio-task.html ; N. J. Smith, "Notes on structured concurrency",
https://vorpus.org/blog/notes-on-structured-concurrency-or-go-statement-considered-harmful/

---

### CONC-3 · MUST · Bound every fan-out and every queue or channel
**Why:** Unbounded concurrency moves the overload somewhere else: the partner API rate-limits or falls over,
the connection pool times out, file descriptors run out, memory spikes. Unbounded queues hide overload until
memory runs out or every item is stale (REL-3).

**Bad / good:**
```python
# Bad: 50,000 concurrent requests.
async with asyncio.TaskGroup() as tg:
    for doc in documents:
        tg.create_task(embed(doc))

# Good: at most 16 in flight; the limit comes from the downstream's capacity or quota.
limit = asyncio.Semaphore(16)

async def embed_bounded(doc: Document) -> Embedding:
    async with limit:
        return await embed(doc)

async with asyncio.TaskGroup() as tg:
    tasks = [tg.create_task(embed_bounded(d)) for d in documents]
```
For very large inputs, creating one task per item still costs memory; use a fixed pool of N workers reading a
bounded `asyncio.Queue(maxsize=...)` instead (see [python-asyncio.md](python-asyncio.md)).
```csharp
await Parallel.ForEachAsync(documents, new ParallelOptions { MaxDegreeOfParallelism = 16, CancellationToken = ct },
    async (doc, token) => await EmbedAsync(doc, token));
var channel = Channel.CreateBounded<Job>(new BoundedChannelOptions(1_000) { FullMode = BoundedChannelFullMode.Wait });
```
**Enforced by:** review.

**Doesn't apply when:** the input size is small and fixed by construction (three known calls in parallel).

**Source:** Hébert, "Queues Don't Fix Overload", https://ferd.ca/queues-don-t-fix-overload.html ; N. J. Smith,
"Some thoughts on asynchronous API design in a post-async/await world" (backpressure),
https://vorpus.org/blog/some-thoughts-on-asynchronous-api-design-in-a-post-asyncawait-world/

---

### CONC-4 · MUST · Eliminate or guard shared mutable state; settle cross-process races in the database
**Why:** A module-level dict mutated by concurrent handlers races in threads, and in asyncio across any `await`
between read and write. Locks in process memory do nothing once there are two replicas. The classic
production bug is check-then-act: `SELECT` stock, check it, `UPDATE` stock, run by two requests at once.

**Bad / good:**
```python
# Bad: check-then-act; two concurrent requests both see stock=1 and both sell it.
item = await session.get(Item, sku)
if item.stock > 0:
    item.stock -= 1

# Good: one atomic statement; the database serialises it and reports whether it applied.
result = await session.execute(
    update(Item).where(Item.sku == sku, Item.stock > 0).values(stock=Item.stock - 1).returning(Item.stock)
)
if result.scalar_one_or_none() is None:
    raise OutOfStock(sku)
```
Other database tools: unique constraints (with `ON CONFLICT`), `SELECT ... FOR UPDATE` in a short
transaction, optimistic concurrency with a version column, `SKIP LOCKED` for work claiming, advisory locks
for singleton jobs. In process: prefer immutable data and message passing; if you must share, an
`asyncio.Lock` around the whole read-modify-write (async) or `threading.Lock` (threads), and never hold an
asyncio lock across slow I/O.

**Enforced by:** review; a concurrency test that runs the operation in parallel and asserts one winner.

**Doesn't apply when:** a per-process cache of immutable values where a duplicate computation is harmless.

**Source:** Kleppmann, *Designing Data-Intensive Applications*, ch. 7 (lost updates, write skew); PostgreSQL
docs, "Explicit Locking", https://www.postgresql.org/docs/current/explicit-locking.html

---

### CONC-5 · MUST · Put a deadline on every awaited I/O and let cancellation flow
**Why:** An await with no deadline can wait forever, holding a task, a connection and a slot in every bound
you set. Cancellation is how timeouts, client disconnects and shutdown reach running work; code that
swallows it keeps doing work no one wants, makes timeouts ineffective, and hangs shutdown until SIGKILL.

**Bad / good:**
```python
# Bad: no deadline; swallowing CancelledError makes the task unkillable.
async def worker() -> None:
    while True:
        try:
            msg = await source.receive()
            await handle(msg)
        except asyncio.CancelledError:
            log.warning("cancelled, continuing")
```
<!-- snippet: conc-5-worker -->
```python
# Good: a deadline per message; a slow or failing message is released, not fatal; cancellation propagates.
async def worker() -> None:
    while True:
        msg = await source.receive()                 # idle wait for work; the client's heartbeat bounds it
        try:
            async with asyncio.timeout(MESSAGE_DEADLINE_S):
                await handle(msg)                    # acks on success
        except TimeoutError:
            log.warning("message.timed_out", message_id=msg.id)
        except Exception:
            log.exception("message.failed", message_id=msg.id)   # this message's boundary (ERR-7)
        finally:
            # Nack whatever is unacked so the broker redelivers or dead-letters it. Bounded, so a dead
            # broker can't hang shutdown; suppressed, so it never replaces a CancelledError on its way out.
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(RELEASE_DEADLINE_S):
                    await msg.release_if_unacked()
```
```csharp
// Bad: token accepted and dropped (CA2016); EF and HttpClient run to completion after the client left.
public async Task<Order> GetAsync(Guid id, CancellationToken ct) => await _db.Orders.FirstAsync(o => o.Id == id);

// Good
public async Task<Order> GetAsync(Guid id, CancellationToken ct) => await _db.Orders.FirstAsync(o => o.Id == id, ct);
```
Python: use `asyncio.timeout()` (3.11+), not a `timeout` parameter on your own async functions (`ASYNC109`).
`asyncio.timeout` raises `TimeoutError` into the code that awaited, so a loop that owns many items catches it
per item; a deadline that escapes the loop kills the worker on the first slow message. If you catch
`CancelledError` to clean up, re-raise it (ERR-8). Shield (`asyncio.shield`) only a step that must
complete, and give it its own timeout. .NET: every async method takes a `CancellationToken` as its last
parameter and passes it to every call that accepts one; link it with a timeout using
`CancellationTokenSource.CreateLinkedTokenSource(ct)` plus `CancelAfter`, and dispose the source.

**Enforced by:** ruff `ASYNC109`, `ASYNC100` (a timeout scope with no await inside); `.NET CA2016` (forward
the token), `CA1068` (token parameter last); review for swallowed cancellation.

**Doesn't apply when:** an operation that must complete once started (committing a transaction you already
began, acking a processed message). Run it with its own short timeout and without the caller's token, and say
why in a comment.

**Source:** Python docs, "Timeouts" and "Task Cancellation",
https://docs.python.org/3/library/asyncio-task.html#timeouts ; CA2016,
https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/ca2016 ; Microsoft,
"Cancellation in managed threads", https://learn.microsoft.com/dotnet/standard/threading/cancellation-in-managed-threads

---

### CONC-6 · MUST · Keep request-scoped objects out of concurrent and background work
**Why:** `HttpContext` is recycled after the response; touching it from background work reads another request's
data or throws. A scoped service captured by a singleton or a background task outlives its scope (captive
dependency). EF Core `DbContext` and SQLAlchemy `Session`/`AsyncSession` are not safe for concurrent use: two
tasks sharing one fail with "A second operation was started on this context" (.NET) or corrupt session state
(Python).

**Bad / good:**
```python
# Bad: TaskGroup children share the request's AsyncSession.
async with asyncio.TaskGroup() as tg:
    for oid in order_ids:
        tg.create_task(session.get(Order, oid))

# Good: one query instead of N concurrent ones (usually the real fix) ...
orders = (await session.scalars(select(Order).where(Order.id.in_(order_ids)))).all()
# ... or a session per task from the sessionmaker, when the work truly must be concurrent.
async def load(oid: OrderId) -> Order | None:
    async with sessionmaker() as s:
        return await s.get(Order, oid)
```
```csharp
// Bad: captures HttpContext and the scoped DbContext into work that outlives the request.
_ = Task.Run(async () => { var user = _http.HttpContext!.User; await _db.SaveChangesAsync(); });

// Good: copy the values you need; create a scope inside the background work.
var userId = User.GetUserId();
await _jobs.Writer.WriteAsync(new AuditJob(userId, orderId), ct);
// In the BackgroundService: await using var scope = _scopes.CreateAsyncScope();
//                           var db = scope.ServiceProvider.GetRequiredService<AppDbContext>();
```
Enable `ValidateScopes` and `ValidateOnBuild` on the service provider so captive dependencies fail at startup.

**Enforced by:** review; `.NET` scope validation (on by default in Development).

**Doesn't apply when:** the object is documented as thread-safe and immutable (an `IOptions<T>` value, a frozen
config object).

**Source:** Microsoft, "ASP.NET Core best practices" (HttpContext isn't thread-safe; don't capture it in background
threads), https://learn.microsoft.com/aspnet/core/fundamentals/best-practices ; EF Core, "DbContext lifetime,
configuration, and initialization" (no concurrent operations), https://learn.microsoft.com/ef/core/dbcontext-configuration/ ;
SQLAlchemy, "Using AsyncSession with Concurrent Tasks",
https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#using-asyncsession-with-concurrent-tasks

---

### CONC-7 · MUST · Make async tests wait on signals, never on sleeps
**Why:** `await asyncio.sleep(0.5)` in a test guesses how long the system takes. On a loaded CI runner the
guess is wrong and the test flakes; everywhere else it wastes half a second per test. Waiting on the actual
signal (an event, a future, a completion source, a queue item) is deterministic and as fast as the code.

**Bad / good:**
```python
# Bad
await consumer.start()
await broker.publish(msg)
await asyncio.sleep(0.5)
assert repo.saved == [msg.id]

# Good: the fake signals when the effect happens; the test awaits it with a generous ceiling.
saved = asyncio.Event()
repo = FakeRepo(on_save=lambda _: saved.set())
await broker.publish(msg)
async with asyncio.timeout(5):          # a ceiling for failure, not a guess for success
    await saved.wait()
assert repo.saved == [msg.id]
```
```csharp
var processed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
var repo = new FakeRepo(onSave: _ => processed.TrySetResult());
await broker.PublishAsync(msg);
await processed.Task.WaitAsync(TimeSpan.FromSeconds(5));
```
Inject time (`TimeProvider` / `FakeTimeProvider` in .NET, a clock parameter in Python) for code that waits on
time, and advance it in the test instead of sleeping.

**Enforced by:** review; ruff `ASYNC110` flags `sleep` polling loops; `test-auditor` agent.

**Doesn't apply when:** an end-to-end smoke test against a real deployed system with no hooks. Poll with a
deadline and a short interval, never a single fixed sleep.

**Source:** Google Testing Blog, "Flaky Tests at Google and How We Mitigate Them",
https://testing.googleblog.com/2016/05/flaky-tests-at-google-and-how-we.html ; Microsoft, `FakeTimeProvider`,
https://learn.microsoft.com/dotnet/api/microsoft.extensions.time.testing.faketimeprovider

---

### CONC-8 · MUST · Use ValueTask and TaskCompletionSource by their contracts (.NET)
**Why:** A `ValueTask` may be backed by a pooled object that is reused after the first await; awaiting it twice,
or reading `.Result` before completion, returns another operation's result or throws. A
`TaskCompletionSource` created without `RunContinuationsAsynchronously` runs awaiting continuations inline on
the thread that calls `SetResult`, which can deadlock or run arbitrary code while the setter holds a lock.

**Bad / good:**
```csharp
// Bad
ValueTask<int> vt = reader.ReadAsync(buffer, ct);
var a = await vt;
var b = await vt;                                     // CA2012
var tcs = new TaskCompletionSource<Result>();         // continuations run inline inside SetResult

// Good
int n = await reader.ReadAsync(buffer, ct);           // await once, directly
Task<int> t = reader.ReadAsync(buffer, ct).AsTask();  // convert if you need to await more than once
var tcs = new TaskCompletionSource<Result>(TaskCreationOptions.RunContinuationsAsynchronously);
```
Return `Task` by default; return `ValueTask` only from hot paths that usually complete synchronously and where
profiling shows allocation pressure.

**Enforced by:** `CA2012` (use ValueTasks correctly); review for `TaskCompletionSource` options.

**Doesn't apply when:** n/a.

**Source:** Toub, "Understanding the Whys, Whats, and Whens of ValueTask",
https://devblogs.microsoft.com/dotnet/understanding-the-whys-whats-and-whens-of-valuetask/ ; Fowler, AsyncGuidance
(TaskCompletionSource), https://github.com/davidfowl/AspNetCoreDiagnosticScenarios/blob/master/AsyncGuidance.md
