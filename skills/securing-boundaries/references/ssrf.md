# Fetching user-supplied URLs safely (SSRF)

Last verified: 2026-11-29. Assumes Python 3.12+ with httpx 0.28+, .NET 10 `SocketsHttpHandler`.

## Contents
- Where SSRF hides
- Default: an egress proxy
- What to block, and why a hostname check isn't enough
- Python: resolve, check, pin, re-check on redirect
- .NET: check at connect time
- Tests that prove it
- Also limit what a successful fetch can do

## Where SSRF hides
Webhook targets, "import from URL", link previews and unfurling, avatar and image fetchers, PDF and HTML renderers
that load sub-resources, OAuth/OIDC discovery URLs supplied by tenants, XML external entities, and URLs stored in the
database by one user and fetched later by a worker. The worker case is the one most often missed: the URL passed
validation once, at write time, and DNS has changed since.

## Default: an egress proxy
Route every fetch of a user-influenced URL through a dedicated egress proxy that enforces the policy (Stripe's
Smokescreen is the open-source reference), and give the fetching workers no other route out. One policy, enforced in one
place, applied to every language and library, including the HTML renderer you can't patch. Use in-process checks below
when a proxy isn't available, or as a second layer.

## What to block, and why a hostname check isn't enough
Block anything that isn't a globally routable unicast address: loopback, RFC 1918 private ranges, link-local
(`169.254.0.0/16`, which includes the cloud metadata address `169.254.169.254`), carrier-grade NAT (`100.64.0.0/10`),
`0.0.0.0/8`, multicast, IPv6 loopback, unique-local (`fc00::/7`, which includes AWS's IPv6 metadata `fd00:ec2::254`) and
link-local (`fe80::/10`). Then unwrap IPv6 forms that embed an IPv4 address (IPv4-mapped `::ffff:a.b.c.d`,
IPv4-translated `::ffff:0:a.b.c.d`, IPv4-compatible `::a.b.c.d`, NAT64 `64:ff9b::/96`, 6to4, Teredo) and check the
embedded address too. Python's `is_global` alone calls `::ffff:0:a9fe:a9fe` and `::169.254.169.254` global.

A check on the hostname string fails because:
- `metadata.attacker.example` can resolve to `169.254.169.254`.
- DNS rebinding: the name resolves to a public IP when you check and a private one when the client connects.
- Alternate encodings: `http://2852039166/`, `http://0xA9FEA9FE/`, `http://[::ffff:169.254.169.254]/`.
- A permitted public URL can answer with `302 Location: http://169.254.169.254/`.

So: resolve, check every resolved address, connect to the address you checked, and repeat on every redirect.

## Python: resolve, check, pin, re-check on redirect
<!-- snippet: sec-4-safe-fetch -->
```python
import asyncio, ipaddress, socket
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin
import httpx

class BlockedDestination(Exception): ...
class ResponseTooLarge(Exception): ...
class TooManyRedirects(Exception): ...

# IPv6 ranges whose low 32 bits are an IPv4 address the packet can end up at.
_EMBEDS_V4 = [ipaddress.ip_network(n) for n in (
    "::ffff:0:0/96",     # IPv4-mapped
    "::ffff:0:0:0/96",   # IPv4-translated (SIIT): ::ffff:0:a9fe:a9fe is 169.254.169.254
    "::/96",             # IPv4-compatible (deprecated), which also covers :: and ::1
    "64:ff9b::/96",      # NAT64 well-known prefix
)]

def is_public_ip(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])   # drop an IPv6 zone id
    candidates = [ip]
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.sixtofour: candidates.append(ip.sixtofour)
        if ip.teredo: candidates.append(ip.teredo[1])
        if any(ip in net for net in _EMBEDS_V4):
            candidates.append(ipaddress.IPv4Address(int(ip) & 0xFFFF_FFFF))
    return all(c.is_global and not c.is_multicast for c in candidates)

async def _lookup(host: str, port: int) -> set[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return {info[4][0] for info in infos}

_DEFAULT_PORT = {"https": 443, "http": 80}

async def safe_fetch(
    url: str, *,
    allowed_schemes: frozenset[str] = frozenset({"https"}),
    allowed_ports: frozenset[int] = frozenset({443}),
    max_bytes: int = 5_000_000,
    deadline: float = 10.0,
    max_redirects: int = 3,
    lookup: Callable[[str, int], Awaitable[set[str]]] = _lookup,   # seam for tests
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    # One budget for everything: DNS, connects, redirects and the whole body. httpx's own
    # timeout is per operation, so a server that drips a byte every few seconds never trips it.
    async with asyncio.timeout(deadline), httpx.AsyncClient(
        transport=transport, follow_redirects=False, trust_env=False, timeout=deadline,
    ) as client:
        for _ in range(max_redirects + 1):
            target = httpx.URL(url)
            port = target.port or _DEFAULT_PORT.get(target.scheme)
            if target.scheme not in allowed_schemes or not target.host or port not in allowed_ports:
                raise BlockedDestination(url)
            addrs = await lookup(target.host, port)
            if not addrs or not all(is_public_ip(a) for a in addrs):   # one private answer rejects the name
                raise BlockedDestination(url)
            pinned = target.copy_with(host=sorted(addrs)[0])           # connect to the checked address
            headers = {"Host": target.netloc.decode(), "Accept-Encoding": "identity"}
            async with client.stream("GET", pinned, headers=headers,
                                     extensions={"sni_hostname": target.host}) as resp:  # TLS verifies the real name
                if resp.is_redirect:
                    url = urljoin(url, resp.headers["location"])
                    continue
                resp.raise_for_status()
                if resp.headers.get("content-encoding", "identity") != "identity":
                    raise ResponseTooLarge(url)   # asked for identity; a compressed body can expand without bound
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        raise ResponseTooLarge(url)
                return bytes(body)
    raise TooManyRedirects(url)
```
Notes:
- `trust_env=False` stops `HTTP(S)_PROXY` from the environment silently routing around the pin.
- httpx doesn't follow redirects unless asked; `requests` does by default (`allow_redirects=False` to stop it).
- Add a host allow-list in front of this when the feature permits one (known webhook providers, your CDN). It's the
  strongest control; IP filtering is for when the destination is genuinely open-ended.
- Ports: 443 only by default. Widen `allowed_ports` (and `allowed_schemes`) per feature, never to "any".
- A deadline that cancels the await doesn't stop a `getaddrinfo` already running in the executor thread; it only
  stops waiting for it. That's enough to bound the request.
- Synchronous code: compute one `time.monotonic()` deadline, resolve in a worker thread you stop waiting for when it
  passes, and give each connect and read only the time remaining. A plain `timeout=` resets on every chunk.

## .NET: check at connect time
`SocketsHttpHandler.ConnectCallback` runs when the socket is opened, for the first request and every redirect, so the
check and the connection use the same resolved address.

```csharp
var handler = new SocketsHttpHandler
{
    AllowAutoRedirect = true, MaxAutomaticRedirections = 3,  // each hop goes through ConnectCallback
    UseProxy = false,
    ConnectCallback = async (ctx, ct) =>
    {
        var addresses = await Dns.GetHostAddressesAsync(ctx.DnsEndPoint.Host, ct);
        if (addresses.Length == 0 || !addresses.All(SsrfPolicy.IsPublic))
            throw new BlockedDestinationException(ctx.DnsEndPoint.Host);
        var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
        try { await socket.ConnectAsync(addresses[0], ctx.DnsEndPoint.Port, ct); return new NetworkStream(socket, ownsSocket: true); }
        catch { socket.Dispose(); throw; }
    },
};
// Register as a named HttpClient used only for user-supplied URLs; set Timeout and MaxResponseContentBufferSize.
```
`SsrfPolicy.IsPublic` implements the same ranges as the Python version: map `IsIPv4MappedToIPv6` addresses with
`MapToIPv4()`, treat the IPv4-translated (`::ffff:0:0:0/96`), IPv4-compatible (`::/96`) and NAT64 (`64:ff9b::/96`)
forms as carrying an IPv4 address too, and reject loopback, private, link-local, unique-local, CGNAT, multicast and
unspecified addresses. Check `ctx.DnsEndPoint.Port` against the allowed ports in the same callback.
`HttpClient.Timeout` covers DNS, connect and the whole body only while the content is buffered (the default
`HttpCompletionOption.ResponseContentRead`, as `GetByteArrayAsync` uses); with `ResponseHeadersRead`, read the stream
under one `CancellationTokenSource` with `CancelAfter`. Leave `AutomaticDecompression` at its default, `None`.
Redirects to a non-HTTPS scheme still need a check: keep `AllowAutoRedirect = false` and loop manually if you must
enforce scheme per hop.

## Tests that prove it
Each should fail if the check is removed. Fake DNS with a resolver seam or a test DNS server rather than real names.

| Input | Expected |
|---|---|
| `https://127.0.0.1/`, `https://[::1]/` | blocked |
| `https://169.254.169.254/latest/meta-data/` | blocked |
| `https://[::ffff:169.254.169.254]/`, `https://[::ffff:0:a9fe:a9fe]/`, `https://[::169.254.169.254]/`, `https://[64:ff9b::a9fe:a9fe]/` | blocked |
| `https://2852039166/` (decimal IP) | blocked |
| A name resolving to `10.0.0.5` | blocked |
| A name resolving to one public and one private address | blocked |
| A public URL that redirects to `http://169.254.169.254/` | blocked at the redirect |
| `file:///etc/passwd`, `gopher://...` | blocked by scheme |
| `https://example.com:8443/` when only 443 is allowed | blocked by port |
| A response larger than the cap, or a compressed one | aborted |
| A server that sends one byte at a time, each within the read timeout | aborted at the overall deadline |

## Also limit what a successful fetch can do
- Never return the raw response body or error text of a server-side fetch to the user; it turns a blind SSRF into a
  readable one. Return a status and your own message.
- On AWS, require IMDSv2 (session tokens) and disable IMDSv1, so a simple GET can't read credentials. Similar hardening
  exists on other clouds; check the platform docs.
- Run fetchers with minimal network reach (separate subnet, egress rules) and no cloud credentials they don't need.

## Sources
- OWASP SSRF Prevention Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
- OWASP API Security Top 10 2023, API7 Server Side Request Forgery: https://owasp.org/API-Security/editions/2023/en/0xa7-server-side-request-forgery/
- Python `ipaddress` docs (`is_global`, `ipv4_mapped`, `sixtofour`, `teredo`): https://docs.python.org/3/library/ipaddress.html
- httpx request extensions (`sni_hostname`): https://www.python-httpx.org/advanced/extensions/ ; timeouts are per operation: https://www.python-httpx.org/advanced/timeouts/
- `asyncio.timeout`: https://docs.python.org/3/library/asyncio-task.html#asyncio.timeout
- RFC 6052 (NAT64 prefix) and RFC 4291 §2.5.5 (IPv4-compatible and IPv4-mapped forms): https://www.rfc-editor.org/rfc/rfc6052 , https://www.rfc-editor.org/rfc/rfc4291#section-2.5.5
- .NET `SocketsHttpHandler.ConnectCallback`: https://learn.microsoft.com/dotnet/api/system.net.http.socketshttphandler.connectcallback
- Stripe Smokescreen: https://github.com/stripe/smokescreen
- AWS, "Use IMDSv2": https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-service.html
