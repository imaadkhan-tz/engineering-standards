# Fetching user-supplied URLs safely (SSRF)

Last verified: 2026-11-28. Assumes Python 3.12+ with httpx, .NET 10 `SocketsHttpHandler`.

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
link-local (`fe80::/10`). Then unwrap IPv6 forms that embed an IPv4 address (IPv4-mapped `::ffff:a.b.c.d`, NAT64
`64:ff9b::/96`, 6to4, Teredo) and check the embedded address too.

A check on the hostname string fails because:
- `metadata.attacker.example` can resolve to `169.254.169.254`.
- DNS rebinding: the name resolves to a public IP when you check and a private one when the client connects.
- Alternate encodings: `http://2852039166/`, `http://0xA9FEA9FE/`, `http://[::ffff:169.254.169.254]/`.
- A permitted public URL can answer with `302 Location: http://169.254.169.254/`.

So: resolve, check every resolved address, connect to the address you checked, and repeat on every redirect.

## Python: resolve, check, pin, re-check on redirect
```python
import ipaddress, socket
from urllib.parse import urljoin
import httpx

_NAT64 = ipaddress.ip_network("64:ff9b::/96")

def _embedded_v4(ip: ipaddress.IPv4Address | ipaddress.IPv6Address):
    if ip.version == 4:
        return ip
    if ip.ipv4_mapped: return ip.ipv4_mapped
    if ip.sixtofour:   return ip.sixtofour
    if ip.teredo:      return ip.teredo[1]
    if ip in _NAT64:   return ipaddress.IPv4Address(int(ip) & 0xFFFF_FFFF)
    return ip

def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])   # drop an IPv6 zone id
    return all(c.is_global and not c.is_multicast for c in {ip, _embedded_v4(ip)})

def _resolve_public(host: str, port: int) -> str:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addrs = {info[4][0] for info in infos}
    if not addrs or not all(_is_public(a) for a in addrs):   # one private answer rejects the name
        raise BlockedDestination(host)
    return sorted(addrs)[0]

def safe_fetch(url: str, *, max_bytes: int = 5_000_000, timeout: float = 5.0, max_redirects: int = 3) -> bytes:
    with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        for _ in range(max_redirects + 1):
            target = httpx.URL(url)
            if target.scheme != "https" or not target.host:
                raise BlockedDestination(url)
            ip = _resolve_public(target.host, target.port or 443)
            pinned = target.copy_with(host=ip)                     # connect to the checked address
            with client.stream("GET", pinned, headers={"Host": target.host},
                               extensions={"sni_hostname": target.host}) as resp:  # TLS still verifies the real name
                if resp.is_redirect:
                    url = urljoin(url, resp.headers["location"])
                    continue
                resp.raise_for_status()
                body = bytearray()
                for chunk in resp.iter_bytes():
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
- Ports: restrict to 443 (and 80 if you must allow plain HTTP) unless the feature needs others.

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
// Register as a named HttpClient used only for user-supplied URLs; set Timeout and a response size cap.
```
`SsrfPolicy.IsPublic` implements the same ranges as the Python version: map `IsIPv4MappedToIPv6` addresses with
`MapToIPv4()`, and reject loopback, private, link-local, unique-local, CGNAT, multicast and unspecified addresses.
Redirects to a non-HTTPS scheme still need a check: keep `AllowAutoRedirect = false` and loop manually if you must
enforce scheme per hop.

## Tests that prove it
Each should fail if the check is removed. Fake DNS with a resolver seam or a test DNS server rather than real names.

| Input | Expected |
|---|---|
| `https://127.0.0.1/`, `https://[::1]/` | blocked |
| `https://169.254.169.254/latest/meta-data/` | blocked |
| `https://[::ffff:169.254.169.254]/`, `https://[64:ff9b::a9fe:a9fe]/` | blocked |
| `https://2852039166/` (decimal IP) | blocked |
| A name resolving to `10.0.0.5` | blocked |
| A name resolving to one public and one private address | blocked |
| A public URL that redirects to `http://169.254.169.254/` | blocked at the redirect |
| `file:///etc/passwd`, `gopher://...` | blocked by scheme |
| A response larger than the cap | aborted |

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
- httpx request extensions (`sni_hostname`): https://www.python-httpx.org/advanced/extensions/
- .NET `SocketsHttpHandler.ConnectCallback`: https://learn.microsoft.com/dotnet/api/system.net.http.socketshttphandler.connectcallback
- Stripe Smokescreen: https://github.com/stripe/smokescreen
- AWS, "Use IMDSv2": https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-service.html
