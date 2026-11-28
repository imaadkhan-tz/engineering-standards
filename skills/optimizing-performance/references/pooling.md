# Connection pools

Last verified: 2026-11-28. Assumes SQLAlchemy 2.x with asyncpg or psycopg 3, Npgsql 9+, PgBouncer 1.21+,
httpx 0.28+, .NET 10 `IHttpClientFactory`.

## Contents
- Why small pools are faster
- Sizing a database pool
- Defaults to know
- PgBouncer and its caveats
- HTTP client pools
- Symptoms and what they mean

## Why small pools are faster

A database server does useful work on roughly as many connections as it has cores, plus some for I/O waits.
Connections beyond that don't add throughput: they queue inside the database, where they contend for locks,
buffers and CPU time slices. Queuing in your pool, in front of the database, is cheaper and easier to observe.
HikariCP's pool-sizing page makes this case with benchmarks and describes the goal as a small pool kept busy, with
callers waiting for connections rather than the database juggling too many.

## Sizing a database pool

1. Start from the server: HikariCP's starting formula, credited to the PostgreSQL project, is
   `connections = (core_count × 2) + effective_spindle_count`, where core count excludes hyper-threads and
   spindles are roughly the number of concurrent I/Os the storage sustains (SSD-backed cloud databases: treat
   as a small number and measure). For an 8-core database, a starting total in the low twenties.
2. That total is for the database, shared by every client. Divide it across instances and workers:
   `per_process_pool = total / (instances × processes_per_instance)`. Gunicorn or uvicorn workers each have their
   own pool.
3. Check the hard limit: `sum of all pools + max_overflow + admin, migration and monitoring connections ≤
   max_connections` with headroom. Autoscaling raises the instance count; size for the maximum.
4. Load-test and watch pool wait time (client) and active versus idle sessions (`pg_stat_activity`). If
   requests wait on the pool while the database has idle CPU, raise slowly. If the database is saturated, a
   bigger pool makes it worse; fix the queries.
5. Set a short pool checkout timeout (1-2 s) so exhaustion fails fast instead of piling requests up (REL-1).

Long transactions hold connections; a transaction that spans a network call (DATA-6) multiplies the pool you
need. Fix that before resizing.

## Defaults to know

| Pool | Default | Note |
|---|---|---|
| SQLAlchemy `QueuePool` | `pool_size=5`, `max_overflow=10`, `pool_timeout=30` | 30 s checkout wait is too long for request paths |
| Npgsql | `Max Pool Size=100`, `Timeout=15` (connect) | 100 per process is large once multiplied by pods |
| EF Core `AddDbContextPool` | pools `DbContext` instances (default 1024), not connections | separate from the Npgsql connection pool |
| PostgreSQL `max_connections` | 100 | each connection is a backend process with its own memory |
| httpx `Limits` | 100 connections, 20 keep-alive | per client instance |

## PgBouncer and its caveats

Put PgBouncer (transaction pooling) in front of PostgreSQL when the number of app processes makes per-process
pools add up past what the server should hold. In transaction mode a server connection is assigned per
transaction, so anything that relies on session state breaks. The PgBouncer feature table lists these as not
supported in transaction pooling:
- `SET`/`RESET` of session parameters (use `SET LOCAL` inside the transaction instead).
- `LISTEN`.
- `WITH HOLD` cursors.
- SQL-level `PREPARE`/`DEALLOCATE`.
- `ON COMMIT PRESERVE/DELETE ROWS` temp tables.
- `LOAD`.
- Session-level advisory locks (`pg_advisory_lock`); use `pg_advisory_xact_lock` in a transaction.

Protocol-level prepared statements work in transaction mode only with `max_prepared_statements` set to a non-zero
value (PgBouncer 1.21 and later). Without it, drivers that prepare statements automatically fail with
"prepared statement does not exist": asyncpg needs `statement_cache_size=0` (and SQLAlchemy's
`prepared_statement_cache_size=0`), Npgsql needs `No Reset On Close=true` and care with `Max Auto Prepare`.
Check what your driver does before switching modes.

Keep the app-side pool small even behind PgBouncer; the bouncer's `default_pool_size` per database/user is the
real limit on server connections.

## HTTP client pools

- One client per dependency per process (CONC-2, PERF-4): `httpx.AsyncClient` in the lifespan;
  `IHttpClientFactory` typed clients in .NET. A new client per request pays DNS, TCP and TLS every time and can
  exhaust ephemeral ports (`TIME_WAIT`).
- .NET: a long-lived `HttpClient` without the factory must set `SocketsHttpHandler.PooledConnectionLifetime`
  (for example 2-5 minutes) or it never sees DNS changes.
- Set `max_connections` per dependency from its rate limit or capacity; that is also your bulkhead (REL-10).
- A pool timeout (`httpx.Timeout(pool=...)`) bounds the wait for a free connection; keep it short.

## Symptoms and what they mean

| Symptom | Likely cause |
|---|---|
| `QueuePool limit of size N overflow M reached, connection timed out` | slow queries or long transactions holding connections; occasionally a pool too small for real concurrency |
| `too many connections` / `remaining connection slots are reserved` | sum of pools across instances exceeds `max_connections` |
| Latency rises with pool size increase | database saturated; the pool was protecting it |
| Many `idle in transaction` sessions | transactions left open across awaits or network calls |
| `prepared statement "..." does not exist` | transaction pooling without prepared-statement support |
| Ephemeral port exhaustion, `TIME_WAIT` storms | a new HTTP client per request |

Sources: HikariCP, "About Pool Sizing", https://github.com/brettwooldridge/HikariCP/wiki/About-Pool-Sizing ;
PgBouncer, "Features", https://www.pgbouncer.org/features.html and "Configuration",
https://www.pgbouncer.org/config.html ; SQLAlchemy, "Connection Pooling",
https://docs.sqlalchemy.org/en/20/core/pooling.html ; Npgsql connection string parameters,
https://www.npgsql.org/doc/connection-string-parameters.html ; Microsoft, "HttpClient guidelines for .NET",
https://learn.microsoft.com/dotnet/fundamentals/networking/http/httpclient-guidelines
