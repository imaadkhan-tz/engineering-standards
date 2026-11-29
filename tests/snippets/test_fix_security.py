"""Snippet tests for securing-boundaries (SEC-3, SEC-4, SEC-6, SEC-10)."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import hmac
import time
from pathlib import Path

import httpx
import pytest

from snippets import load

# --- SEC-4: safe_fetch ------------------------------------------------------------------------

BLOCKED_ADDRESSES = [
    "127.0.0.1", "10.0.0.5", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
    "::1", "::", "fd00:ec2::254", "fe80::1%eth0",
    "::ffff:169.254.169.254",    # IPv4-mapped
    "::ffff:0:a9fe:a9fe",        # IPv4-translated: is_global alone says True
    "::ffff:0:169.254.169.254",  # same, dotted
    "::169.254.169.254",         # IPv4-compatible: is_global alone says True
    "::127.0.0.1",
    "64:ff9b::a9fe:a9fe",        # NAT64
    "2002:a9fe:a9fe::",          # 6to4
]
PUBLIC_ADDRESSES = ["8.8.8.8", "93.184.215.14", "2606:4700::1111", "::ffff:8.8.8.8"]


@pytest.fixture(scope="module")
def fetch():
    return load("sec-4-safe-fetch")


@pytest.mark.parametrize("addr", BLOCKED_ADDRESSES)
def test_is_public_ip_blocks_private_and_embedded_v4(fetch, addr):
    assert fetch["is_public_ip"](addr) is False


@pytest.mark.parametrize("addr", PUBLIC_ADDRESSES)
def test_is_public_ip_allows_public(fetch, addr):
    assert fetch["is_public_ip"](addr) is True


DNS = {
    "example.com": {"93.184.215.14"},
    "v6.example": {"2606:4700::1111"},
    "mixed.example": {"93.184.215.14", "10.0.0.5"},
    "meta.example": {"::ffff:0:a9fe:a9fe"},
}


async def fake_lookup(host: str, port: int) -> set[str]:
    if host == "slowdns.example":
        await asyncio.sleep(5)
    if host in DNS:
        return DNS[host]
    # IP literals resolve locally without any network traffic.
    infos = await asyncio.get_running_loop().getaddrinfo(host, port)
    return {info[4][0] for info in infos}


def make_transport(seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path == "/redirect-to-metadata":
            return httpx.Response(302, headers={"location": "https://169.254.169.254/latest/meta-data/"})
        if path == "/drip":
            async def drip():
                for _ in range(100):
                    await asyncio.sleep(0.05)   # each chunk well inside any per-read timeout
                    yield b"x" * 10
            return httpx.Response(200, content=drip())
        if path == "/big":
            return httpx.Response(200, content=b"x" * 2_000)
        if path == "/gzip-bomb":
            bomb = gzip.compress(b"\0" * 5_000_000)

            async def once():
                yield bomb
            return httpx.Response(200, content=once(), headers={"content-encoding": "gzip"})
        return httpx.Response(200, content=b"hello")
    return httpx.MockTransport(handler)


def run_fetch(fetch, url: str, **kw):
    seen: list[httpx.Request] = []
    kw.setdefault("lookup", fake_lookup)
    kw.setdefault("transport", make_transport(seen))
    return asyncio.run(fetch["safe_fetch"](url, **kw)), seen


def test_fetch_connects_to_checked_ip_with_real_host_and_sni(fetch):
    body, seen = run_fetch(fetch, "https://example.com/ok")
    assert body == b"hello"
    (req,) = seen
    assert req.url.host == "93.184.215.14"
    assert req.headers["host"] == "example.com"
    assert req.extensions["sni_hostname"] == "example.com"
    assert req.headers["accept-encoding"] == "identity"


def test_fetch_pins_ipv6(fetch):
    body, seen = run_fetch(fetch, "https://v6.example/ok")
    assert body == b"hello" and seen[0].url.host == "2606:4700::1111"


@pytest.mark.parametrize("url", [
    "https://169.254.169.254/latest/meta-data/",
    "https://[::ffff:169.254.169.254]/",
    "https://[::ffff:0:a9fe:a9fe]/",
    "https://[::169.254.169.254]/",
    "https://2852039166/",
    "https://meta.example/",                 # name resolving to an embedded metadata address
    "https://mixed.example/",                # one public and one private answer
    "https://example.com/redirect-to-metadata",
    "https://example.com:8443/",             # port not allowed
    "http://example.com/",                   # scheme not allowed
    "file:///etc/passwd",
])
def test_fetch_blocks(fetch, url):
    with pytest.raises(fetch["BlockedDestination"]):
        run_fetch(fetch, url)


def test_signature_accepts_allowed_ports_and_schemes(fetch):
    body, seen = run_fetch(fetch, "https://example.com:8443/ok", allowed_ports=frozenset({443, 8443}))
    assert body == b"hello" and seen[0].headers["host"] == "example.com:8443"


def test_fetch_caps_body_size(fetch):
    with pytest.raises(fetch["ResponseTooLarge"]):
        run_fetch(fetch, "https://example.com/big", max_bytes=1_000)


def test_fetch_refuses_compressed_body(fetch):
    with pytest.raises(fetch["ResponseTooLarge"]):
        run_fetch(fetch, "https://example.com/gzip-bomb")


def test_deadline_covers_the_whole_body(fetch):
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        run_fetch(fetch, "https://example.com/drip", deadline=0.5)
    assert time.monotonic() - start < 2.0


def test_deadline_covers_dns(fetch):
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        run_fetch(fetch, "https://slowdns.example/", deadline=0.3)
    assert time.monotonic() - start < 2.0


# --- SEC-6: legacy bcrypt ---------------------------------------------------------------------

@pytest.fixture(scope="module")
def bc():
    return load("sec-6-bcrypt-legacy")


def test_bcrypt_rejects_over_72_bytes_with_a_typed_error(bc):
    with pytest.raises(bc["PasswordTooLong"]):
        bc["hash_bcrypt"]("a" * 73)
    with pytest.raises(bc["PasswordTooLong"]):
        bc["hash_bcrypt"]("é" * 37)          # 37 characters, 74 bytes


def test_bcrypt_round_trip_at_the_limit(bc):
    stored = bc["hash_bcrypt"]("a" * 72)
    assert bc["verify_bcrypt"]("a" * 72, stored)
    assert not bc["verify_bcrypt"]("b" * 72, stored)


def test_bcrypt_verifies_hashes_made_by_a_truncating_library(bc):
    import bcrypt
    legacy = bcrypt.hashpw(("p" * 80).encode()[:72], bcrypt.gensalt(rounds=4))  # what bcrypt < 5 stored
    assert bc["verify_bcrypt"]("p" * 80, legacy)    # no ValueError from bcrypt 5


# --- SEC-10: webhook verification -------------------------------------------------------------

SECRET = b"k" * 32


@pytest.fixture(scope="module")
def wh():
    return load("sec-10-verify-webhook")


def sign(body: bytes, ts: str) -> str:
    return hmac.new(SECRET, ts.encode() + b"." + body, hashlib.sha256).hexdigest()


def test_webhook_accepts_a_valid_signature(wh):
    ts = str(int(time.time()))
    wh["verify_webhook"](b'{"id":1}', sign(b'{"id":1}', ts), ts, SECRET)


@pytest.mark.parametrize("timestamp", ["1e9", "", "abc", None])
def test_webhook_bad_timestamp_is_invalid_signature(wh, timestamp):
    with pytest.raises(wh["InvalidSignature"]):
        wh["verify_webhook"](b"{}", "00" * 32, timestamp, SECRET)


@pytest.mark.parametrize("signature", ["abé", "zz", "abc", "", None])
def test_webhook_bad_signature_header_is_invalid_signature(wh, signature):
    ts = str(int(time.time()))
    with pytest.raises(wh["InvalidSignature"]):
        wh["verify_webhook"](b"{}", signature, ts, SECRET)


def test_webhook_wrong_mac_and_stale_timestamp(wh):
    ts = str(int(time.time()))
    with pytest.raises(wh["InvalidSignature"]):
        wh["verify_webhook"](b"{}", sign(b"{x}", ts), ts, SECRET)
    old = str(int(time.time()) - 3_600)
    with pytest.raises(wh["StaleWebhook"]):
        wh["verify_webhook"](b"{}", sign(b"{}", old), old, SECRET)
    assert issubclass(wh["StaleWebhook"], wh["InvalidSignature"])


# --- SEC-3: path containment ------------------------------------------------------------------

@pytest.fixture(scope="module")
def paths():
    return load("sec-3-safe-path")


@pytest.mark.parametrize("name", ["", ".", "sub/..", "../etc/passwd", "a/../../x", "/etc/passwd", "link/secret"])
def test_resolve_inside_rejects_base_and_escapes(paths, tmp_path, name):
    base = tmp_path / "uploads"
    base.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (base / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(paths["InvalidPath"]):
        paths["resolve_inside"](base, name)


def test_resolve_inside_allows_files_under_base(paths, tmp_path):
    base = tmp_path / "uploads"
    base.mkdir()
    assert paths["resolve_inside"](base, "a/report.pdf") == (base / "a" / "report.pdf").resolve()
    assert isinstance(paths["resolve_inside"](base, "x.txt"), Path)
