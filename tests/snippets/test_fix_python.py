"""Executes the snippets in python-standards, writing-concurrent-code, instrumenting-code and
optimizing-performance, and checks the behaviour their prose promises."""
import asyncio
import contextlib
import gc
import io
import json
import logging
import os
import subprocess
import sys
import textwrap
import types
from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from snippets import code, load


# --- PY-1: Pydantic v2 model -------------------------------------------------------------------


@pytest.fixture
def create_order() -> Any:
    from pydantic import BaseModel

    class OrderLineIn(BaseModel):
        sku: str

    return load("py-1-create-order", {"OrderLineIn": OrderLineIn})["CreateOrder"]


def test_py1_whitespace_only_customer_ref_is_rejected(create_order: Any) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="customer_ref"):
        create_order(customer_ref="   ", lines=[{"sku": "A"}])


def test_py1_customer_ref_is_stripped_before_the_length_check(create_order: Any) -> None:
    from pydantic import ValidationError

    assert create_order(customer_ref="  c-1 ", lines=[{"sku": "A"}]).customer_ref == "c-1"
    assert len(create_order(customer_ref=f" {'x' * 64} ", lines=[{"sku": "A"}]).customer_ref) == 64
    with pytest.raises(ValidationError, match="customer_ref"):
        create_order(customer_ref="x" * 65, lines=[{"sku": "A"}])


def test_py1_non_string_customer_ref_is_a_validation_error(create_order: Any) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="string_type"):
        create_order(customer_ref=123, lines=[{"sku": "A"}])


def test_py1_unknown_fields_and_duplicate_skus_are_rejected(create_order: Any) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="extra_forbidden"):
        create_order(customer_ref="c-1", lines=[{"sku": "A"}], is_admin=True)
    with pytest.raises(ValidationError, match="duplicate sku"):
        create_order(customer_ref="c-1", lines=[{"sku": "A"}, {"sku": "A"}])


# --- PY-19: settings ---------------------------------------------------------------------------

DB_URL = "postgresql+asyncpg://orders:s3cret-pw@db/orders"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for key in list(os.environ):
        if key.upper().startswith("ORDERS_"):
            monkeypatch.delenv(key)
    return monkeypatch


def test_py19_typo_in_an_environment_variable_fails_startup(env: pytest.MonkeyPatch) -> None:
    load_settings = load("py-19-settings")["load_settings"]
    env.setenv("ORDERS_DATABASE_URL", DB_URL)
    env.setenv("ORDERS_HTTP_TIMOUT_SECONDS", "10")
    with pytest.raises(RuntimeError, match="ORDERS_HTTP_TIMOUT_SECONDS"):
        load_settings()


def test_py19_lowercase_typo_also_fails_and_the_value_is_not_echoed(env: pytest.MonkeyPatch) -> None:
    load_settings = load("py-19-settings")["load_settings"]
    env.setenv("ORDERS_DATABASE_URL", DB_URL)
    env.setenv("orders_db_pasword", "hunter2")
    with pytest.raises(RuntimeError, match="orders_db_pasword") as err:
        load_settings()
    assert "hunter2" not in str(err.value)


def test_py19_valid_environment_loads_and_masks_the_secret(env: pytest.MonkeyPatch) -> None:
    load_settings = load("py-19-settings")["load_settings"]
    env.setenv("ORDERS_DATABASE_URL", DB_URL)
    env.setenv("ORDERS_HTTP_TIMEOUT_SECONDS", "10")
    settings = load_settings()
    assert settings.http_timeout_seconds == 10.0
    assert settings.database_url.get_secret_value() == DB_URL
    assert "s3cret-pw" not in repr(settings)
    assert "s3cret-pw" not in str(settings.database_url)


def test_py19_missing_secret_fails_startup(env: pytest.MonkeyPatch) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="database_url"):
        load("py-19-settings")["load_settings"]()


# --- PY-8: lifespan ----------------------------------------------------------------------------


@dataclass
class Deps:
    engine: Any
    http: Any
    settings: Any


class FakeEngine:
    disposed = False

    async def dispose(self) -> None:
        self.disposed = True


def load_py8(env: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    from contextlib import asynccontextmanager

    import httpx
    from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

    settings = load("py-19-settings")
    env.setenv("ORDERS_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'app.db'}")
    return load("py-8-lifespan", {
        "FastAPI": object, "AsyncEngine": AsyncEngine, "create_async_engine": create_async_engine,
        "httpx": httpx, "asynccontextmanager": asynccontextmanager, "AsyncGenerator": AsyncGenerator,
        "Settings": settings["Settings"], "load_settings": settings["load_settings"], "Deps": Deps,
    })


def test_py8_engine_gets_the_secret_value_not_the_mask(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ns = load_py8(env, tmp_path)
    engine = ns["build_engine"](ns["load_settings"]())
    try:
        assert engine.url.database == str(tmp_path / "app.db")
        assert engine.pool.size() == 10
    finally:
        asyncio.run(engine.dispose())


def test_py8_lifespan_closes_what_it_opened(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ns = load_py8(env, tmp_path)
    engine = FakeEngine()
    ns["build_engine"] = lambda settings: engine
    app = types.SimpleNamespace(state=types.SimpleNamespace())

    async def run() -> None:
        async with ns["lifespan"](app):
            assert not app.state.deps.http.is_closed
            assert app.state.deps.http.timeout.read == 5.0

    asyncio.run(run())
    assert app.state.deps.http.is_closed
    assert engine.disposed


def test_py8_engine_is_disposed_when_a_later_startup_step_fails(env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ns = load_py8(env, tmp_path)
    engine = FakeEngine()
    ns["build_engine"] = lambda settings: engine

    def broken_deps(**_: object) -> None:
        raise RuntimeError("wiring failed")

    ns["Deps"] = broken_deps

    async def run() -> None:
        async with ns["lifespan"](types.SimpleNamespace(state=types.SimpleNamespace())):
            pass

    with pytest.raises(RuntimeError, match="wiring failed"):
        asyncio.run(run())
    assert engine.disposed


# --- PY-15 + PY-29: the strict pytest config and the Hypothesis conftest, run together ---------


@pytest.fixture
def strict_project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text(code("py-15-pytest-config"), encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "conftest.py").write_text(code("py-29-hypothesis-profiles"), encoding="utf-8")
    (tests / "test_props.py").write_text(textwrap.dedent("""
        from hypothesis import given, strategies as st

        @given(st.integers())
        def test_int_round_trips_through_str(x: int) -> None:
            assert int(str(x)) == x
    """), encoding="utf-8")
    return tmp_path


def run_pytest(project: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    drop = {"CI", "HYPOTHESIS_REPLAY_CI", "PYTEST_ADDOPTS", "PYTHONWARNINGS", "GITHUB_TOKEN"}
    clean = {k: v for k, v in os.environ.items() if k not in drop}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
        cwd=project, env={**clean, **env}, capture_output=True, text=True, timeout=120, check=False,
    )


@pytest.mark.parametrize("ci", ["", "1"], ids=["dev-profile", "ci-profile"])
def test_py29_conftest_loads_under_the_py15_config(strict_project: Path, ci: str) -> None:
    result = run_pytest(strict_project, **({"CI": ci} if ci else {}))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


def test_py29_replay_opt_in_degrades_to_a_warning_when_github_is_unreachable(strict_project: Path) -> None:
    # A proxy on a closed local port makes the download fail fast and offline.
    dead = "http://127.0.0.1:9"
    proxies = {k: dead for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}
    result = run_pytest(strict_project, "--force-enable-socket",
                        HYPOTHESIS_REPLAY_CI="1", NO_PROXY="", no_proxy="", **proxies)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "HypothesisWarning" in result.stdout


# --- DATA-10: tenant filter --------------------------------------------------------------------


@pytest.fixture
def tenant_db() -> Iterator[tuple[Any, Any]]:
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import (DeclarativeBase, Mapped, MappedAsDataclass, ORMExecuteState, Session,
                                mapped_column, with_loader_criteria)

    ns = load("data-10-tenant-filter", {
        "MappedAsDataclass": MappedAsDataclass, "Mapped": Mapped, "mapped_column": mapped_column,
        "event": event, "Session": Session, "ORMExecuteState": ORMExecuteState,
        "with_loader_criteria": with_loader_criteria,
    })

    class Base(MappedAsDataclass, DeclarativeBase):
        pass

    class Order(ns["TenantScoped"], Base):
        __tablename__ = "orders"
        id: Mapped[int] = mapped_column(primary_key=True, init=False)

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add_all([Order(tenant_id=1), Order(tenant_id=2)])
        s.commit()
    try:
        yield engine, Order
    finally:
        event.remove(Session, "do_orm_execute", ns["_tenant_filter"])  # it listens on every Session
        engine.dispose()


def test_data10_tenant_sees_only_its_rows(tenant_db: tuple[Any, Any]) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    engine, order = tenant_db
    with Session(engine, info={"tenant_id": 1}) as s:
        assert [o.tenant_id for o in s.scalars(select(order))] == [1]
        assert s.get(order, 2) is None


def test_data10_fails_closed_and_opts_out_by_name(tenant_db: tuple[Any, Any]) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    engine, order = tenant_db
    with Session(engine) as s:
        with pytest.raises(KeyError, match="tenant_id"):
            s.execute(select(order))
        with pytest.raises(KeyError, match="tenant_id"):
            s.execute(select(1))  # a health check needs the opt-out too
        assert s.execute(select(1).execution_options(all_tenants=True)).scalar() == 1
        assert len(s.scalars(select(order).execution_options(all_tenants=True)).all()) == 2


def test_data10_core_table_through_the_session_is_not_filtered(tenant_db: tuple[Any, Any]) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    engine, order = tenant_db
    with Session(engine, info={"tenant_id": 1}) as s:
        assert len(s.execute(select(order.__table__)).all()) == 2  # the documented caveat


# --- CONC-5: per-message deadline in a worker loop ---------------------------------------------


class Msg:
    def __init__(self, id: int, behaviour: str, *, release_hangs: bool = False) -> None:
        self.id, self.behaviour, self.release_hangs = id, behaviour, release_hangs
        self.acked = self.released = False

    async def release_if_unacked(self) -> None:
        self.released = True
        if self.release_hangs:
            await asyncio.sleep(10)  # a dead broker


class Source:
    def __init__(self, msgs: list[Msg]) -> None:
        self._msgs = list(msgs)
        self.drained = asyncio.Event()

    async def receive(self) -> Msg:
        if self._msgs:
            return self._msgs.pop(0)
        self.drained.set()
        await asyncio.Event().wait()  # idle: no more work
        raise AssertionError("unreachable")


async def handle(msg: Msg) -> None:
    if msg.behaviour == "slow":
        await asyncio.sleep(1)
    elif msg.behaviour == "boom":
        raise ValueError("bad payload")
    msg.acked = True


class FakeLog:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, object]]] = []

    def warning(self, event: str, **kw: object) -> None:
        self.events.append(("warning", event, kw))

    def exception(self, event: str, **kw: object) -> None:
        self.events.append(("exception", event, kw))


def load_worker(source: Source, log: FakeLog) -> dict[str, Any]:
    return load("conc-5-worker", {
        "asyncio": asyncio, "contextlib": contextlib, "source": source, "handle": handle, "log": log,
        "MESSAGE_DEADLINE_S": 0.05, "RELEASE_DEADLINE_S": 0.05,
    })


def test_conc5_worker_survives_a_timeout_and_a_failing_message() -> None:
    msgs = [Msg(1, "slow"), Msg(2, "boom"), Msg(3, "ok")]
    log = FakeLog()

    async def scenario() -> None:
        source = Source(msgs)
        task = asyncio.create_task(load_worker(source, log)["worker"]())
        await asyncio.wait_for(source.drained.wait(), 2)
        assert not task.done(), task.exception() if task.done() else None
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert [m.released for m in msgs] == [True, True, True]
    assert [m.acked for m in msgs] == [False, False, True]
    assert [(level, event, kw["message_id"]) for level, event, kw in log.events] == [
        ("warning", "message.timed_out", 1), ("exception", "message.failed", 2)]


def test_conc5_cancellation_propagates_even_when_the_release_hangs() -> None:
    msg = Msg(1, "slow", release_hangs=True)

    async def scenario() -> None:
        task = asyncio.create_task(load_worker(Source([msg]), FakeLog())["worker"]())
        await asyncio.sleep(0.01)  # inside handle(), before its deadline
        task.cancel()
        done, _ = await asyncio.wait({task}, timeout=1)
        assert task in done, "shutdown hung on the release"
        assert task.cancelled(), "the cancellation was swallowed or replaced"

    asyncio.run(scenario())
    assert msg.released


# --- metrics.md: the outcome label survives every exit path ------------------------------------


class Recorder:
    def __init__(self) -> None:
        self.points: list[tuple[float, dict[str, str]]] = []

    def record(self, value: float, attributes: dict[str, str]) -> None:
        self.points.append((value, attributes))


@dataclass
class Job:
    type: str = "receipt"


class AppError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def run_job_with(process_error: BaseException | None) -> tuple[Recorder, BaseException | None]:
    ns = load("metrics-job-outcome", {"Job": Job, "AppError": AppError})
    recorder = Recorder()
    ns["job_duration"] = recorder

    async def process(job: Job) -> None:
        if process_error is not None:
            raise process_error

    ns["process"] = process
    try:
        asyncio.run(ns["run_job"](Job()))
    except BaseException as exc:  # noqa: BLE001 - the test inspects whatever escaped
        return recorder, exc
    return recorder, None


@pytest.mark.parametrize(("error", "outcome"), [
    (None, "ok"),
    (AppError("card_declined"), "card_declined"),
    (asyncio.CancelledError(), "cancelled"),
    (RuntimeError("bug"), "error"),
], ids=["ok", "app-error", "cancelled", "unexpected"])
def test_metrics_outcome_is_recorded_and_the_original_exception_escapes(
        error: BaseException | None, outcome: str) -> None:
    recorder, escaped = run_job_with(error)
    assert type(escaped) is type(error)
    assert [attrs for _, attrs in recorder.points] == [{"app.job.type": "receipt", "outcome": outcome}]


# --- structured-logging.md: setup, redaction, tracebacks ---------------------------------------


@contextlib.contextmanager
def configured_logging(*, json_output: bool) -> Iterator[io.StringIO]:
    import structlog

    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    redaction = load("structlog-redaction", {"structlog": structlog})
    setup = load("structlog-setup", {"redact_sensitive": redaction["redact_sensitive"]})
    setup["configure_logging"](json=json_output)
    stream = io.StringIO()
    root.handlers[0].setStream(stream)  # type: ignore[attr-defined]
    try:
        yield stream
    finally:
        structlog.reset_defaults()
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


def last_json_line(stream: io.StringIO) -> dict[str, Any]:
    return json.loads(stream.getvalue().strip().splitlines()[-1])


def assert_rendered_traceback(event: dict[str, Any]) -> None:
    assert "exc_info" not in event, event
    (exc,) = event["exception"]
    assert exc["exc_type"] == "ZeroDivisionError"
    assert exc["frames"], "the stack is missing"
    assert all("locals" not in frame for frame in exc["frames"])


def test_structlog_stdlib_library_errors_keep_their_traceback() -> None:
    with configured_logging(json_output=True) as stream:
        try:
            1 / 0  # noqa: B018
        except ZeroDivisionError:
            logging.getLogger("sqlalchemy.engine").exception("library failed")
        event = last_json_line(stream)
    assert event["event"] == "library failed"
    assert_rendered_traceback(event)


def test_structlog_app_errors_keep_their_traceback() -> None:
    import structlog

    with configured_logging(json_output=True) as stream:
        try:
            1 / 0  # noqa: B018
        except ZeroDivisionError:
            structlog.get_logger().exception("app failed", order_id=7)
        event = last_json_line(stream)
    assert event["order_id"] == 7
    assert_rendered_traceback(event)


def test_structlog_redacts_sensitive_keys_at_any_depth() -> None:
    import structlog

    with configured_logging(json_output=True) as stream:
        structlog.get_logger().info("login", token="canary-1", headers={"Authorization": "Bearer canary-2"},
                                    user_id=7)
        line = stream.getvalue()
    assert "canary" not in line
    event = json.loads(line)
    assert event["token"] == "[REDACTED]"
    assert event["headers"] == {"Authorization": "[REDACTED]"}
    assert event["user_id"] == 7


def test_structlog_console_mode_still_renders_library_tracebacks() -> None:
    with configured_logging(json_output=False) as stream:
        try:
            1 / 0  # noqa: B018
        except ZeroDivisionError:
            logging.getLogger("httpx").exception("library failed")
        output = stream.getvalue()
    assert "library failed" in output
    assert "ZeroDivisionError" in output


# --- structured-logging.md: the wide event middleware ------------------------------------------


async def call_middleware(app: Any) -> None:
    middleware = load("wide-event-middleware")["WideEventMiddleware"](app)

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b""}

    async def send(message: dict[str, Any]) -> None:
        pass

    await middleware({"type": "http", "method": "GET"}, receive, send)


def wide_event(app: Any, expected: type[BaseException] | None) -> dict[str, Any]:
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        if expected is None:
            asyncio.run(call_middleware(app))
        else:
            with pytest.raises(expected):
                asyncio.run(call_middleware(app))
    (event,) = [e for e in logs if e["event"] == "http.request"]
    return event


def test_wide_event_cancelled_request_is_a_499_and_cancellation_still_propagates() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        raise asyncio.CancelledError

    event = wide_event(app, asyncio.CancelledError)
    assert event["http_response_status_code"] == 499
    assert event["error_type"] == "CancelledError"
    assert event["log_level"] == "info"


def test_wide_event_unhandled_error_is_a_500() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        raise RuntimeError("bug")

    event = wide_event(app, RuntimeError)
    assert event["http_response_status_code"] == 500
    assert (event["error_type"], event["log_level"]) == ("RuntimeError", "error")


def test_wide_event_records_the_status_the_app_sent() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    event = wide_event(app, None)
    assert (event["http_response_status_code"], event["error_type"]) == (201, None)


# --- caching.md: single-flight -----------------------------------------------------------------


def single_flight() -> Any:
    return load("single-flight")["SingleFlight"]()


def test_single_flight_concurrent_callers_share_one_call() -> None:
    calls = 0

    async def fetch() -> int:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return 42

    async def scenario() -> tuple[list[int], int]:
        sf = single_flight()
        results = await asyncio.gather(*(sf.do("k", fetch) for _ in range(5)))
        await asyncio.sleep(0)
        return results, len(sf._inflight)

    results, inflight = asyncio.run(scenario())
    assert results == [42] * 5
    assert calls == 1
    assert inflight == 0


def test_single_flight_cancelling_the_first_caller_does_not_fail_the_others() -> None:
    calls = 0

    async def fetch() -> int:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return 42

    async def scenario() -> list[object]:
        sf = single_flight()
        first = asyncio.create_task(sf.do("k", fetch))
        await asyncio.sleep(0.01)
        second = asyncio.create_task(sf.do("k", fetch))
        await asyncio.sleep(0.01)
        first.cancel()
        return await asyncio.gather(first, second, return_exceptions=True)

    first, second = asyncio.run(scenario())
    assert isinstance(first, asyncio.CancelledError)
    assert second == 42
    assert calls == 1


def test_single_flight_failure_reaches_every_caller_and_is_not_cached() -> None:
    calls = 0

    async def failing() -> int:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        raise ValueError("upstream down")

    async def scenario() -> list[object]:
        sf = single_flight()
        first = await asyncio.gather(sf.do("k", failing), sf.do("k", failing), return_exceptions=True)
        again = await asyncio.gather(sf.do("k", failing), return_exceptions=True)
        return [*first, *again]

    results = asyncio.run(scenario())
    assert [type(r) for r in results] == [ValueError, ValueError, ValueError]
    assert calls == 2


def test_single_flight_abandoned_computation_leaves_no_unretrieved_errors() -> None:
    async def failing() -> int:
        await asyncio.sleep(0.02)
        raise ValueError("upstream down")

    async def scenario() -> tuple[list[dict[str, Any]], int]:
        errors: list[dict[str, Any]] = []
        asyncio.get_running_loop().set_exception_handler(lambda _, ctx: errors.append(ctx))
        sf = single_flight()
        only = asyncio.create_task(sf.do("k", failing))
        await asyncio.sleep(0.005)
        only.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await only
        await asyncio.sleep(0.05)  # the shared task finishes on its own
        gc.collect()
        await asyncio.sleep(0)
        return errors, len(sf._inflight)

    errors, inflight = asyncio.run(scenario())
    assert errors == []
    assert inflight == 0
