"""Executes the snippets in evolving-schemas, designing-apis, building-reliable-services and
designing-modules, and checks the behaviour their prose promises."""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import sys
import textwrap
import time
import types
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from snippets import load


# --- DATA-3: the backfill repairs rows that differ, not only NULLs --------------------------------


def _users_model() -> tuple[Any, Any]:
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

    class Base(DeclarativeBase):
        pass

    class User(Base):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)
        email: Mapped[str | None]
        email_address: Mapped[str | None]

    return Base, User


def test_data_3_backfill_copies_rows_that_differ() -> None:
    from sqlalchemy import create_engine, select, update
    from sqlalchemy.orm import sessionmaker

    base, user = _users_model()
    engine = create_engine("sqlite://")
    base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory.begin() as s:
        s.add_all([
            user(id=1, email="a@x", email_address=None),     # never touched since the expand
            user(id=2, email="c@x", email_address="b@x"),    # an old replica changed email after a dual write
            user(id=3, email="d@x", email_address="d@x"),    # already in sync
        ])
    op = mock.MagicMock()
    ns = load("data-3-backfill", {"op": op, "select": select, "update": update, "User": user, "time": time})

    ns["backfill"](factory, batch=1, pause_s=0)
    ns["backfill"](factory, batch=1, pause_s=0)              # idempotent: a re-run changes nothing

    with factory() as s:
        rows = s.execute(select(user.id, user.email, user.email_address).order_by(user.id)).all()
    assert [(r.email, r.email_address) for r in rows] == [("a@x", "a@x"), ("c@x", "c@x"), ("d@x", "d@x")]


# --- DATA-4: only the named unique constraint means "email taken" ---------------------------------


class EmailTaken(Exception):
    pass


def _data_4() -> dict[str, Any]:
    from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

    class Base(DeclarativeBase):
        pass

    class Tenant(Base):
        __tablename__ = "tenants"
        id: Mapped[int] = mapped_column(primary_key=True)

    return load("data-4-constraint-violation", {
        "Base": Base, "Tenant": Tenant, "UniqueConstraint": UniqueConstraint, "CheckConstraint": CheckConstraint,
        "ForeignKey": ForeignKey, "Mapped": Mapped, "mapped_column": mapped_column, "Session": Session,
        "IntegrityError": IntegrityError, "EmailTaken": EmailTaken,
    })


class _FailingSession:
    """Raises the IntegrityError psycopg 3 would produce for the given constraint name."""

    def __init__(self, constraint: str | None, with_diag: bool = True) -> None:
        self.constraint, self.with_diag, self.added = constraint, with_diag, []

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        from sqlalchemy.exc import IntegrityError

        orig = types.SimpleNamespace(diag=types.SimpleNamespace(constraint_name=self.constraint)) \
            if self.with_diag else Exception("UNIQUE constraint failed")
        raise IntegrityError("INSERT INTO users ...", {}, orig)


def test_data_4_model_creates_and_names_its_constraints() -> None:
    from sqlalchemy import create_engine

    ns = _data_4()
    user = ns["User"]
    names = {c.name for c in user.__table__.constraints}
    assert {"uq_users_tenant_email", "ck_users_email_lowercase"} <= names
    user.metadata.create_all(create_engine("sqlite://"))     # every CHECK names a real column


def test_data_4_maps_only_the_named_unique_violation() -> None:
    from sqlalchemy.exc import IntegrityError

    register = _data_4()["register"]
    with pytest.raises(EmailTaken) as taken:
        register(_FailingSession("uq_users_tenant_email"), 1, "a@x")
    assert isinstance(taken.value.__cause__, IntegrityError)
    for other in ("users_tenant_id_fkey", "ck_users_email_lowercase", None):
        with pytest.raises(IntegrityError):
            register(_FailingSession(other), 1, "a@x")
    with pytest.raises(IntegrityError):                       # a driver with no diag: not guessed at
        register(_FailingSession(None, with_diag=False), 1, "a@x")


def test_data_4_returns_the_user_on_success() -> None:
    register = _data_4()["register"]
    session = mock.MagicMock()
    user = register(session, 7, "a@x")
    session.add.assert_called_once_with(user)
    assert (user.tenant_id, user.email) == (7, "a@x")


# --- DATA-13: reads after the user's own write go to the primary ----------------------------------


def _data_13() -> dict[str, Any]:
    # Annotation stand-ins: sqlalchemy.ext.asyncio needs greenlet, and only the routing logic is under test.
    placeholders = {name: object for name in ("Request", "Response", "CreateOrder", "OrderOut", "Order",
                                              "AsyncSession")}
    return load("data-13-read-your-writes", {
        **placeholders, "async_sessionmaker": list,
        "timedelta": timedelta, "datetime": datetime, "UTC": UTC,
        "primary_sessions": "primary", "replica_sessions": "replica",
    })


def test_data_13_routes_reads_after_a_write_to_the_primary() -> None:
    ns = _data_13()
    request = types.SimpleNamespace(session={})
    assert ns["sessions_for"](request) == "replica"
    ns["note_write"](request)
    assert ns["sessions_for"](request) == "primary"
    long_ago = datetime.now(UTC) - ns["READ_YOUR_WRITES"] - timedelta(seconds=1)
    request.session["last_write_at"] = long_ago.isoformat()
    assert ns["sessions_for"](request) == "replica"


# --- API-3: the downstream key covers the whole scope ---------------------------------------------


def test_api_3_downstream_key_is_stable_and_scoped() -> None:
    key = load("api-3-downstream-key", {"json": json, "hashlib": hashlib})["downstream_key"]
    base = key("acct_1", "POST /v1/payments", "k-123")
    assert base == key("acct_1", "POST /v1/payments", "k-123")             # same on every retry
    assert len(base) == 64 and int(base, 16) >= 0
    assert base != key("acct_1", "POST /v1/refunds", "k-123")               # operation is part of it
    assert base != key("acct_2", "POST /v1/payments", "k-123")
    assert base != key("acct_1", "POST /v1/payments", "k-123", step="refund")
    assert key("a:b", "op", "c") != key("a", "op", "b:c")                    # no delimiter ambiguity
    assert key("a", "b:op", "c") != key("a:b", "op", "c")


# --- API-3: a missing Idempotency-Key is a 400, not FastAPI's 422 ---------------------------------


class IdempotencyKeyRequired(Exception):
    pass


@pytest.fixture
def payments_app() -> tuple[Any, list[dict[str, Any]]]:
    from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel

    class CreatePayment(BaseModel):
        amount: int

    @dataclass
    class Principal:
        account_id: str

    calls: list[dict[str, Any]] = []

    async def idempotent(session: object, *, scope: tuple[str, str], key: str, fingerprint: bytes,
                         run: Any) -> Response:
        calls.append({"session": session, "scope": scope, "key": key, "fingerprint": fingerprint})
        return Response(status_code=201)

    router = APIRouter()
    load("api-3-idempotency-header", {
        "router": router, "Depends": Depends, "Header": Header, "Response": Response,
        "CreatePayment": CreatePayment, "Principal": Principal, "AsyncSession": object,
        "authenticate": lambda: Principal("acct_1"), "db_session": lambda: "session",
        "IdempotencyKeyRequired": IdempotencyKeyRequired, "idempotent": idempotent,
        "fingerprint": lambda body: b"fp", "payments": types.SimpleNamespace(create=None),
    })
    app = FastAPI()
    app.include_router(router)

    @app.exception_handler(IdempotencyKeyRequired)
    async def required(request: Request, exc: IdempotencyKeyRequired) -> JSONResponse:
        return JSONResponse({"code": "idempotency_key_required"}, status_code=400,
                            media_type="application/problem+json")

    return app, calls


def test_api_3_missing_or_empty_key_is_400(payments_app: tuple[Any, list[dict[str, Any]]]) -> None:
    from fastapi.testclient import TestClient

    app, calls = payments_app
    with TestClient(app) as client:
        for headers in ({}, {"Idempotency-Key": ""}):
            r = client.post("/v1/payments", json={"amount": 1999}, headers=headers)
            assert r.status_code == 400, r.text
            assert r.json()["code"] == "idempotency_key_required"
    assert calls == []


def test_api_3_key_reaches_the_idempotent_flow(payments_app: tuple[Any, list[dict[str, Any]]]) -> None:
    from fastapi.testclient import TestClient

    app, calls = payments_app
    with TestClient(app) as client:
        r = client.post("/v1/payments", json={"amount": 1999}, headers={"Idempotency-Key": "k-1"})
        assert r.status_code == 201
        too_long = client.post("/v1/payments", json={"amount": 1999}, headers={"Idempotency-Key": "k" * 256})
        assert too_long.status_code == 422
    assert calls == [{"session": "session", "scope": ("acct_1", "POST /v1/payments"), "key": "k-1",
                      "fingerprint": b"fp"}]


# --- API-11: webhook verification fails closed with InvalidSignature ------------------------------


class InvalidSignature(Exception):
    pass


SECRET = b"whsec-test"


def _sign(msg_id: str, timestamp: str, body: bytes, secret: bytes = SECRET) -> str:
    mac = hmac.new(secret, f"{msg_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return base64.b64encode(mac).decode()


def _api_11(**extra: Any) -> dict[str, Any]:
    from fastapi import Depends
    from sqlalchemy.dialects.postgresql import insert

    return load("api-11-webhook-verify", {
        "base64": base64, "hmac": hmac, "hashlib": hashlib, "time": time, "TOLERANCE_SECONDS": 300,
        "InvalidSignature": InvalidSignature, "Request": object, "Response": _Response,
        "AsyncSession": object, "Depends": Depends, "db_session": lambda: None, "insert": insert,
        "SECRET": SECRET, **extra,
    })


@dataclass
class _Response:
    status_code: int


def test_api_11_accepts_a_valid_v1_signature_among_several() -> None:
    verify = _api_11()["verify"]
    ts, body = str(int(time.time())), b'{"type":"payment.succeeded"}'
    sig = _sign("msg_1", ts, body)
    verify(SECRET, "msg_1", ts, body, f"v1,{sig}")
    verify(SECRET, "msg_1", ts, body, f"v1,{_sign('msg_1', ts, body, b'old-secret')} v1,{sig}")


@pytest.mark.parametrize("case", ["unversioned", "other-version", "non-ascii", "bad-timestamp", "stale",
                                  "wrong-body", "empty"])
def test_api_11_rejects_with_invalid_signature(case: str) -> None:
    verify = _api_11()["verify"]
    now = str(int(time.time()))
    body = b'{"type":"payment.succeeded"}'
    sig = _sign("msg_1", now, body)
    args = {
        "unversioned": (now, body, sig),                       # no "v1," prefix: must not be accepted
        "other-version": (now, body, f"v2,{sig}"),
        "non-ascii": (now, body, "v1,abé"),                    # str compare_digest raises TypeError here
        "bad-timestamp": ("1e9", body, f"v1,{_sign('msg_1', '1e9', body)}"),
        "stale": (str(int(time.time()) - 3600), body, f"v1,{_sign('msg_1', str(int(time.time()) - 3600), body)}"),
        "wrong-body": (now, b"{}", f"v1,{sig}"),
        "empty": ("", body, ""),
    }[case]
    with pytest.raises(InvalidSignature):
        verify(SECRET, "msg_1", *args)


def test_api_11_receive_rejects_missing_headers_and_inserts_once() -> None:
    from sqlalchemy.dialects import postgresql

    ns = _api_11()

    class Session:
        def __init__(self) -> None:
            self.statements: list[Any] = []

        @asynccontextmanager
        async def begin(self) -> AsyncGenerator[None]:
            yield

        async def execute(self, stmt: Any) -> None:
            self.statements.append(stmt)

    from sqlalchemy import Column, LargeBinary, MetaData, Table, Text

    inbox = Table("webhook_inbox", MetaData(), Column("id", Text, primary_key=True), Column("body", LargeBinary))
    ns["WebhookInbox"] = inbox

    def request(headers: dict[str, str], body: bytes) -> Any:
        async def read() -> bytes:
            return body
        return types.SimpleNamespace(headers=headers, body=read)

    body = b'{"type":"payment.succeeded"}'
    session = Session()
    with pytest.raises(InvalidSignature):                     # not a KeyError, so not a 500
        asyncio.run(ns["receive"](request({"webhook-id": "msg_1"}, body), session))
    assert session.statements == []

    ts = str(int(time.time()))
    headers = {"webhook-id": "msg_1", "webhook-timestamp": ts, "webhook-signature": f"v1,{_sign('msg_1', ts, body)}"}
    response = asyncio.run(ns["receive"](request(headers, body), session))
    assert response.status_code == 204
    assert len(session.statements) == 1
    sql = str(session.statements[0].compile(dialect=postgresql.dialect()))
    assert sql.startswith("INSERT INTO webhook_inbox") and "ON CONFLICT DO NOTHING" in sql


# --- REL-1: the downstream deadline header is never negative -------------------------------------


class DeadlineExceeded(Exception):
    pass


def test_rel_1_downstream_header_is_positive_or_fails_fast() -> None:
    deadline_cls = load("rel-1-deadline-header", {"dataclass": dataclass, "time": time,
                                                   "DeadlineExceeded": DeadlineExceeded})["Deadline"]
    header = deadline_cls.within(1.0).downstream_header()["x-request-timeout-ms"]
    assert 900 < int(header) <= 950
    for seconds in (0.03, 0.0005, -1.0):                       # under the 50 ms margin, or already past
        with pytest.raises(DeadlineExceeded):
            deadline_cls.within(seconds).downstream_header()


# --- REL-13: readiness flips at preStop; shutdown survives a slow consumer ------------------------


class _FakeClient:
    instances: list["_FakeClient"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.closed = False
        _FakeClient.instances.append(self)

    async def aclose(self) -> None:
        self.closed = True


def _rel_13(run_consumer: Any) -> dict[str, Any]:
    from fastapi import FastAPI, Request, Response

    _FakeClient.instances.clear()
    ns = load("rel-13-shutdown", {
        "asynccontextmanager": asynccontextmanager, "AsyncGenerator": AsyncGenerator, "FastAPI": FastAPI,
        "Request": Request, "Response": Response, "asyncio": asyncio, "DEFAULT_TIMEOUT": 5.0,
        "httpx": types.SimpleNamespace(AsyncClient=_FakeClient), "run_consumer": run_consumer,
        "log": logging.getLogger("rel-13"),
    })
    ns["PRESTOP_S"], ns["CONSUMER_DRAIN_S"] = 0, 0.2
    return ns


def test_rel_13_slow_consumer_is_cancelled_and_client_still_closed() -> None:
    cancelled = asyncio.Event()

    async def stubborn_consumer(stop: asyncio.Event) -> None:
        try:
            await asyncio.sleep(60)                               # ignores the stop event
        except asyncio.CancelledError:
            cancelled.set()
            raise

    ns = _rel_13(stubborn_consumer)

    async def main() -> float:
        started = time.monotonic()
        async with ns["lifespan"](ns["app"]):
            await asyncio.sleep(0)
            started = time.monotonic()
        return time.monotonic() - started

    elapsed = asyncio.run(main())                                 # no TimeoutError escapes the lifespan
    assert elapsed < 2
    assert cancelled.is_set()
    assert _FakeClient.instances[0].closed


def test_rel_13_prestop_fails_readiness_and_stops_the_consumer() -> None:
    from fastapi import Request, Response
    from fastapi.testclient import TestClient

    seen_stop = []

    async def consumer(stop: asyncio.Event) -> None:
        await stop.wait()
        seen_stop.append(True)

    ns = _rel_13(consumer)
    app = ns["app"]

    @app.get("/readyz")
    async def readyz(request: Request) -> Response:
        return Response(status_code=503 if request.app.state.draining else 200)

    with TestClient(app) as client:
        assert client.get("/readyz").status_code == 200
        assert client.get("/internal/prestop").status_code == 204
        assert client.get("/readyz").status_code == 503       # served while the server still accepts
        assert app.state.stop.is_set()
    assert seen_stop == [True]
    assert _FakeClient.instances[0].closed


# --- DES-8: the event test walks every subclass and cannot pass vacuously -------------------------


def _write_shop(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in [m for m in sys.modules if m == "shop" or m.startswith("shop.")]:
        monkeypatch.delitem(sys.modules, name)
    yield tmp_path
    for name in [m for m in sys.modules if m == "shop" or m.startswith("shop.")]:
        del sys.modules[name]


BASE_EVENTS = {
    "shop/__init__.py": "",
    "shop/events/__init__.py": """
        from pydantic import BaseModel

        class IntegrationEvent(BaseModel):
            pass
    """,
    "shop/events/orders.py": """
        from shop.events import IntegrationEvent

        class OrderEvent(IntegrationEvent):
            tenant_id: str

        class OrderShipped(OrderEvent):
            order_id: str
    """,
}


def test_des_8_finds_an_offender_in_an_unimported_subpackage(shop: Path) -> None:
    _write_shop(shop, {**BASE_EVENTS, "shop/events/billing/__init__.py": "", "shop/events/billing/invoices.py": """
        from shop.events import IntegrationEvent

        class InvoiceSent(IntegrationEvent):
            invoice_id: str
    """})
    ns = load("des-8-tenant-events-walk")
    with pytest.raises(AssertionError, match="InvoiceSent"):
        ns["test_every_integration_event_carries_tenant"]()
    from shop.events import IntegrationEvent

    assert {c.__name__ for c in ns["all_subclasses"](IntegrationEvent)} == {"OrderEvent", "OrderShipped",
                                                                           "InvoiceSent"}


def test_des_8_passes_when_every_event_carries_tenant(shop: Path) -> None:
    _write_shop(shop, BASE_EVENTS)
    load("des-8-tenant-events-walk")["test_every_integration_event_carries_tenant"]()


def test_des_8_refuses_to_pass_with_no_events(shop: Path) -> None:
    _write_shop(shop, {k: v for k, v in BASE_EVENTS.items() if not k.endswith("orders.py")})
    with pytest.raises(AssertionError, match="vacuously"):
        load("des-8-tenant-events-walk")["test_every_integration_event_carries_tenant"]()
