# Security rules: full entries

Last verified: 2026-11-29. Assumes Python 3.12+, Pydantic 2.x, SQLAlchemy 2.x, .NET 10, OWASP Top 10:2025,
OWASP API Security Top 10 2023, ASVS 5.0, OWASP Top 10 for LLM Applications 2025, OWASP Agentic Top 10 2026.

## Contents
- SEC-1 Authorize every object, function and property
- SEC-2 Explicit, bounded input schemas; no entity binding
- SEC-3 Injection, deserialization and XML
- SEC-4 SSRF
- SEC-5 Secrets
- SEC-6 Passwords
- SEC-7 LLM and agent features
- SEC-8 Rate limits and quotas
- SEC-9 Token validation
- SEC-10 Vetted crypto, constant-time comparison
- SEC-11 CORS
- SEC-12 Errors and security logging
- SEC-13 Threat modelling
- SEC-14 Browser sessions: cookies, CSRF, session renewal, PKCE

---

### SEC-1 · MUST · Authorize every object, function and property access server-side, deny by default, with negative tests
**Why:** Broken object-level authorization (BOLA, also called IDOR) is OWASP API1:2023, and broken access control is
A01:2025. The failure is always the same: the handler authenticates the caller, loads the record by the id it was
given, and never checks the record belongs to the caller. Function-level (API5, admin routes reachable by users) and
property-level (API3, fields a role may not read or write) checks fail the same way.

**Bad / good:**
```python
# Bad: any authenticated user can read any document.
@router.get("/documents/{doc_id}")
def get_document(doc_id: UUID, user: User = Depends(current_user), s: Session = Depends(db)):
    return s.get_one(Document, doc_id)

# Good: ownership is part of the query; absence and denial look the same (404).
@router.get("/documents/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: UUID, user: User = Depends(current_user), s: Session = Depends(db)):
    doc = s.scalars(select(Document).where(
        Document.id == doc_id, Document.tenant_id == user.tenant_id, Document.owner_id == user.id
    )).one_or_none()
    if doc is None:
        raise HTTPException(status_code=404)
    return DocumentOut.model_validate(doc, from_attributes=True)

def test_other_users_document_is_not_found(client, make_user, make_document):
    alice, bob = make_user(), make_user()
    doc = make_document(owner=alice)
    assert client.get(f"/documents/{doc.id}", headers=auth(bob)).status_code == 404
```
```csharp
// Resource-based authorization: the policy sees the loaded resource, not just the route.
var doc = await db.Documents.FindAsync([id], ct);
if (doc is null) return TypedResults.NotFound();
var result = await authz.AuthorizeAsync(User, doc, Policies.CanReadDocument);
if (!result.Succeeded) return TypedResults.NotFound();
```
Centralise the decision (one policy function or `IAuthorizationHandler` per resource type) so every handler calls the
same code. See [authorization.md](authorization.md) for list endpoints, bulk operations and property-level rules.

**Enforced by:** negative tests per endpoint; `security-reviewer` agent; architecture test that every handler taking
an id calls the policy.

**Doesn't apply when:** the resource is public by design (published content). Make that explicit in the code
(`@public_resource`), so its absence elsewhere is visible.

**Source:** OWASP API Security Top 10 2023 (API1, API3, API5), https://owasp.org/API-Security/editions/2023/en/0x11-t10/ ;
OWASP Top 10:2025 A01, https://owasp.org/Top10/2025/ ; OWASP Authorization Cheat Sheet,
https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html

---

### SEC-2 · MUST · Parse input into explicit, bounded schemas; never bind bodies to entities or serialise entities out
**Why:** Binding a request body onto a persistence model lets the caller set any mapped column: `role`, `tenant_id`,
`price`, `email_verified` (mass assignment, part of API3:2023). Returning the entity leaks every column, including the
ones added next year. Unbounded strings and lists are a denial-of-service vector (API4:2023).

**Bad / good:**
```python
# Bad
@router.patch("/users/{user_id}")
def update_user(user_id: UUID, body: dict, ...):
    for k, v in body.items(): setattr(user, k, v)

# Good: an explicit input model, unknown fields rejected, every field bounded; a separate output model.
class UpdateProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    locale: Literal["en", "fr", "de"] | None = None

class UserOut(BaseModel):
    id: UUID
    display_name: str
```
```csharp
// Bad: public async Task<IActionResult> Update([FromBody] User user)
// Good: a request record, mapped field by field; a response record.
public sealed record UpdateProfileRequest([MaxLength(80)] string? DisplayName, string? Locale);
```
System.Text.Json ignores unknown properties and accepts `null` for non-nullable members by default; configure it to
reject both (`dotnet-standards`, NET-23). Bound the request body at the server too (`MaxRequestBodySize` in Kestrel,
the proxy's limit for Uvicorn), and cap decompressed size for uploads and archives.

**Enforced by:** review; `security-reviewer` agent; a test that sends an unknown privileged field and expects 422.

**Doesn't apply when:** consuming third-party responses, where a tolerant reader that ignores unknown fields is correct
(`designing-apis`, API-2). Still validate what you use.

**Source:** OWASP Mass Assignment Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Mass_Assignment_Cheat_Sheet.html ;
OWASP API Security Top 10 2023 (API3, API4)

---

### SEC-3 · MUST · Keep data out of code paths: parameterised SQL, argument-list processes, autoescaped templates, safe deserializers
**Why:** Injection (A05:2025) happens whenever input is concatenated into something that gets interpreted: SQL, a shell
line, a template, an LDAP filter, a deserializer that instantiates types. `pickle`, `yaml.load` with the full loader,
.NET `BinaryFormatter` and Newtonsoft `TypeNameHandling` other than `None` execute code chosen by whoever wrote the bytes.

**Bad / good:**
```python
# SQL
s.execute(text(f"SELECT * FROM users WHERE email = '{email}'"))           # Bad
s.execute(text("SELECT * FROM users WHERE email = :email"), {"email": email})  # Good

# Shell
subprocess.run(f"convert {path} out.png", shell=True)                     # Bad
subprocess.run(["convert", "--", str(path), "out.png"], check=True, timeout=30)  # Good

# Deserialization
yaml.load(data, Loader=yaml.Loader); pickle.loads(blob)                   # Bad on untrusted bytes
yaml.safe_load(data); Model.model_validate_json(blob)                     # Good
```
```csharp
db.Users.FromSqlRaw($"SELECT * FROM users WHERE email = '{email}'");      // Bad
db.Users.FromSql($"SELECT * FROM users WHERE email = {email}");           // Good: interpolation becomes a parameter
```
Identifiers (column names for sorting, table names) can't be parameters: map them from an allow-list. XML: parse
untrusted XML with `defusedxml` (Python) or `XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit }` (.NET).
See [input-and-injection.md](input-and-injection.md).

**Enforced by:** ruff `S608` (SQL string building), `S602`/`S604`/`S605` (shell), `S301` (pickle), `S506` (unsafe YAML),
`S701` (Jinja2 autoescape off), `S307` (`eval`), `S314` (`xml.etree` parsing); .NET `CA2100`, `CA3001`, `CA3006`,
`CA2300`, `CA2326`, `CA2327`, `CA3075`.

**Doesn't apply when:** the "input" is a compile-time constant in your own code. Note it, because the next edit may not keep it constant.

**Source:** OWASP Top 10:2025 A05; OWASP Query Parameterization Cheat Sheet,
https://cheatsheetseries.owasp.org/cheatsheets/Query_Parameterization_Cheat_Sheet.html ; OWASP Deserialization Cheat Sheet,
https://cheatsheetseries.owasp.org/cheatsheets/Deserialization_Cheat_Sheet.html ; Microsoft, "BinaryFormatter security guide",
https://learn.microsoft.com/dotnet/standard/serialization/binaryformatter-security-guide

---

### SEC-4 · MUST · Fetch user-supplied URLs only through an allow-list that checks the resolved IP and every redirect
**Why:** A webhook target, an "import from URL" or a link preview lets an attacker make your server request
`http://169.254.169.254/` (cloud credentials), `http://localhost:6379/` or an internal admin API. A hostname check alone
fails to DNS names that resolve to private addresses, to rebinding, to IPv4-mapped IPv6, and to redirects.

**Bad / good:**
```python
resp = httpx.get(body.url, follow_redirects=True)          # Bad

data = await safe_fetch(body.url, max_bytes=5_000_000, deadline=10.0)   # Good: https on 443 only; see ssrf.md
```
Default: route all user-URL fetches through an egress proxy that enforces the policy (for example Stripe's Smokescreen),
so every service gets it for free. In-process: allow-list scheme and port, resolve, reject private, loopback,
link-local, unique-local and metadata ranges (including IPv6 forms that embed them), connect to the checked IP,
re-check on each redirect, and bound DNS, connect and body with one deadline. Full code in [ssrf.md](ssrf.md).

**Enforced by:** tests for each blocked range and a redirect to one; `security-reviewer` agent; ruff `S310` flags
`urllib.request.urlopen` on dynamic URLs.

**Doesn't apply when:** the URL comes only from your own configuration, never from users, tenants or stored user data.

**Source:** OWASP SSRF Prevention Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html ;
OWASP API Security Top 10 2023 API7; OWASP Top 10:2025 A01 (SSRF folded into broken access control)

---

### SEC-5 · MUST · Load secrets from a secret manager or workload identity; scan for them and design for rotation
**Why:** Secrets in code, config files, images, CI logs or committed `.env` files are found by scrapers within minutes
of a push. Environment variables are the 12-factor default, and OWASP now ranks them a last resort: every process and
child process can read them, and they end up in crash dumps, debug pages and logs. A secret that can't be rotated
without downtime doesn't get rotated.

**Bad / good:**
```python
API_KEY = "sk_live_..."                                     # Bad
settings = Settings(_env_file=".env")  # with .env committed  # Bad

# Good: workload identity where the platform supports it (no secret at all), else a manager.
credential = DefaultAzureCredential()  # or AWS IAM role / GCP workload identity
secret = SecretClient(vault_url, credential).get_secret("psp-api-key").value
```
```csharp
builder.Configuration.AddAzureKeyVault(new Uri(vaultUri), new DefaultAzureCredential());
```
CI to cloud: OIDC federation (GitHub `id-token: write`) instead of stored cloud keys. Rotation: accept two valid
credentials during rollover. See [secrets-and-crypto.md](secrets-and-crypto.md).

**Enforced by:** gitleaks (or trufflehog) in pre-commit and CI; GitHub push protection; ruff `S105`/`S106` (hard-coded
passwords); `scan_diff` hook; .NET `CA5403` (hard-coded certificate).

**Doesn't apply when:** local development against throwaway credentials, kept in a gitignored file that is never the
source of truth and never copied into an image.

**Source:** OWASP Secrets Management Cheat Sheet (§5.1 on environment variables, §8 on detection),
https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html ; The Twelve-Factor App, "Config",
https://12factor.net/config

---

### SEC-6 · MUST · Delegate passwords to an IdP, or hash with Argon2id at OWASP parameters or stronger
**Why:** Fast hashes (SHA-256, MD5) and unsalted hashes are cracked at billions of guesses per second after a dump.
Most services shouldn't store passwords at all: an OIDC identity provider brings MFA, breach detection and lockout.

**Bad / good:**
```python
hashlib.sha256(password.encode()).hexdigest()               # Bad

from argon2 import PasswordHasher                            # Good (argon2-cffi)
ph = PasswordHasher()   # defaults use RFC 9106's low-memory profile, above the OWASP minimum
stored = ph.hash(password)
ph.verify(stored, attempt)            # raises VerifyMismatchError on mismatch
if ph.check_needs_rehash(stored): stored = ph.hash(attempt)
```
Order of preference (OWASP Password Storage Cheat Sheet): an IdP; Argon2id with at least m=19 MiB, t=2, p=1; scrypt
(N=2^17, r=8, p=1) where Argon2id is unavailable; PBKDF2-HMAC-SHA256 with at least 600,000 iterations only where
FIPS-140 compliance is required; bcrypt (work factor 10 or more, 72-byte input limit) only in legacy systems.
.NET has no built-in Argon2id: prefer the IdP, or ASP.NET Core Identity's PBKDF2 hasher with its iteration count
checked against OWASP's current figures.

**Enforced by:** ruff `S324` (insecure hash functions); `security-reviewer` agent.

**Doesn't apply when:** hashing non-secret, high-entropy values such as API keys you generated (32 random bytes):
a keyed HMAC-SHA256 or plain SHA-256 is enough there, since there is nothing to brute-force.

**Source:** OWASP Password Storage Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html ;
RFC 9106 (Argon2), https://www.rfc-editor.org/rfc/rfc9106

---

### SEC-7 · MUST · In LLM features the model proposes and code holding the user's authority disposes
**Why:** Prompt injection (LLM01:2025) can't be prevented by instructions to the model. Any text the model reads (a
document, an email, a web page, a tool result) can steer it. So whatever the model can cause, an attacker who controls
that text can cause. The defence is architectural: tools run with the end user's permissions and are authorized per
call, model output is validated like any other untrusted input (LLM05), irreversible actions need human approval
(LLM06, ASI02), and retrieval only returns what the user may read (LLM08).

**Bad / good:**
```python
# Bad: the tool runs SQL the model wrote, with the service's credentials.
def run_query(sql: str) -> list[dict]: return admin_engine.execute(text(sql)).mappings().all()

# Good: a narrow tool, typed arguments, the caller's identity, authorization inside the tool.
class RefundArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: UUID
    amount: Annotated[Decimal, Field(gt=0, le=500)]

def refund_tool(args: RefundArgs, *, acting_user: User) -> ProposedAction:
    order = orders.get_for_user(args.order_id, acting_user)        # SEC-1 applies to tools
    return ProposedAction(kind="refund", order_id=order.id, amount=args.amount,
                          requires_confirmation=True)               # a human confirms; code executes
```
Full patterns (RAG filtering, output handling, secrets, consumption limits, the "lethal trifecta") are in
[llm-features.md](llm-features.md).

**Enforced by:** tests with injected instructions in retrieved content; `security-reviewer` agent.

**Doesn't apply when:** the model has no tools, no private data and its output only goes to the same user who wrote the
input. Output handling (LLM05) still applies if the output is rendered or stored.

**Source:** OWASP Top 10 for LLM Applications 2025, https://genai.owasp.org/llm-top-10/ ; OWASP Top 10 for Agentic
Applications 2026, https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/

---

### SEC-8 · MUST · Rate-limit and set quotas per identity on every endpoint, tightest on expensive and enumerable ones
**Why:** Without limits, one client can exhaust CPU, database connections, a paid third-party quota or an LLM budget
(API4:2023), or automate a business flow such as signup, OTP checks, gift-card redemption or scraping (API6:2023).
Login and password reset without limits invite credential stuffing.

**Bad / good:** Bad: no limit, or one global limit per IP that a botnet or a NAT'd office defeats. Good: limits keyed on
the authenticated identity (and IP for anonymous routes), tighter buckets for login, reset, OTP, search, export and
anything that calls a paid API; a `429` with `Retry-After`; quotas per tenant for cost-bearing work.
```csharp
builder.Services.AddRateLimiter(o => o.AddPolicy("per-user", ctx =>
    RateLimitPartition.GetFixedWindowLimiter(
        ctx.User.FindFirstValue("sub") ?? ctx.Connection.RemoteIpAddress?.ToString() ?? "anon",
        _ => new FixedWindowRateLimiterOptions { PermitLimit = 10, Window = TimeSpan.FromMinutes(1) })));
app.MapPost("/login", Login).RequireRateLimiting("per-user");
```
In Python, enforce at the gateway or with middleware backed by a shared store (Redis), since per-process counters
multiply by the number of workers.

**Enforced by:** a test that exceeds the limit and expects 429; gateway configuration reviewed with the route list.

**Doesn't apply when:** internal endpoints called only by a bounded set of your own services. Those still need
backpressure (`building-reliable-services`, REL-3).

**Source:** OWASP API Security Top 10 2023 (API4, API6); ASP.NET Core rate limiting middleware,
https://learn.microsoft.com/aspnet/core/performance/rate-limit

---

### SEC-9 · MUST · Validate tokens with pinned algorithms and check issuer, audience and expiry
**Why:** JWT libraries have shipped with "trust the `alg` header" defaults: `alg: none` accepted, or an RS256 public key
used as an HS256 secret. A token minted for another service (wrong `aud`) or by another tenant's issuer is valid
cryptographically and wrong for you.

**Bad / good:**
```python
claims = jwt.decode(token, key, options={"verify_signature": False})       # Bad
claims = jwt.decode(token, key)                                             # Bad: no algorithms, no audience

claims = jwt.decode(                                                        # Good (PyJWT)
    token, signing_key, algorithms=["RS256"],
    audience="api://orders", issuer="https://login.example.com/",
    options={"require": ["exp", "iss", "aud", "sub"]}, leeway=30,
)
```
```csharp
o.TokenValidationParameters = new TokenValidationParameters {
    ValidIssuer = issuer, ValidAudience = "api://orders",
    ValidAlgorithms = [SecurityAlgorithms.RsaSha256],
    ValidateIssuer = true, ValidateAudience = true, ValidateLifetime = true, ValidateIssuerSigningKey = true,
};
```
Fetch signing keys from the issuer's JWKS with caching; keep access tokens short-lived; put nothing secret in the
payload (it's only base64). Prefer the platform's OIDC middleware to hand-written validation.

**Enforced by:** tests rejecting `alg: none`, wrong `aud`, wrong `iss`, expired; .NET `CA5404` (token validation
disabled), `CA5405` (validator delegate always returns true).

**Doesn't apply when:** opaque tokens validated by introspection against the issuer. The same audience and expiry
questions apply to the introspection response.

**Source:** OWASP JSON Web Token Cheat Sheet (unsecured `alg: none`, HMAC key entropy),
https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_Cheat_Sheet.html ; RFC 8725 "JSON Web Token
Best Current Practices", https://www.rfc-editor.org/rfc/rfc8725 ; PyJWT API, https://pyjwt.readthedocs.io/en/stable/api.html

---

### SEC-10 · MUST · Use vetted high-level crypto: AEAD, a CSPRNG, constant-time comparison, keys of at least 32 bytes
**Why:** Hand-assembled crypto fails in ways tests don't catch: AES-CBC without a MAC (padding oracles), reused nonces,
`random` for tokens (predictable), `==` on HMACs (timing leak), short HMAC keys, and TLS certificate verification
turned off to get past an error, which lets anyone on the path read and change the traffic. Generated code reaches for
all of these.

**Bad / good:**
```python
token = "".join(random.choices(string.ascii_letters, k=20))     # Bad: predictable
if sig == expected: ...                                          # Bad: timing leak
httpx.get(url, verify=False)                                     # Bad: no TLS certificate verification

token = secrets.token_urlsafe(32)                                # Good: 256 bits from the OS CSPRNG
if not hmac.compare_digest(sig, expected): raise InvalidSignature()
nonce = os.urandom(12)                                           # cryptography's AESGCM; never reuse a nonce
blob = nonce + AESGCM(key).encrypt(nonce, data, aad)             # store the nonce with the ciphertext
httpx.get(url, verify=ssl.create_default_context(cafile=ca_path)) # trust a private CA; keep verification on
```
```csharp
var token = RandomNumberGenerator.GetBytes(32);
if (!CryptographicOperations.FixedTimeEquals(sig, expected)) throw new InvalidSignatureException();
```
HMAC keys: at least 32 bytes of random data for HMAC-SHA256 (RFC 2104 discourages keys shorter than the hash output).
Prefer a library's higher-level construct (Fernet, a KMS envelope-encryption API) over raw primitives.

**Enforced by:** ruff `S311` (non-crypto random), `S324` (weak hashes), `S413` (pycrypto), `S501` (TLS verification
off); .NET `CA5394` (insecure randomness), `CA5350`/`CA5351` (weak/broken algorithms), `CA5401` (non-default IV),
`CA5359` (certificate validation disabled); `scan_diff` hook; review for `==` on secrets.

**Doesn't apply when:** randomness for non-security uses (sampling, jitter, test data). `random` is fine there; say so in a comment.

**Source:** OWASP Cryptographic Storage Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html ;
Python `secrets` and `hmac.compare_digest` docs, https://docs.python.org/3/library/secrets.html ; RFC 2104 §3 (key length),
https://www.rfc-editor.org/rfc/rfc2104

---

### SEC-11 · MUST · Allow CORS only for explicit origins; never reflect the request origin with credentials
**Why:** Reflecting `Origin` into `Access-Control-Allow-Origin` with `Access-Control-Allow-Credentials: true` lets any
website make authenticated requests as your logged-in user and read the responses. Some frameworks do this silently:
Starlette's `CORSMiddleware` with `allow_origins=["*"]` and `allow_credentials=True` echoes the caller's origin.

**Bad / good:**
```python
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True)          # Bad: reflects any origin
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,                   # Good: explicit list
                   allow_credentials=True, allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
```
```csharp
p.SetIsOriginAllowed(_ => true).AllowCredentials();                                       // Bad
p.WithOrigins("https://app.example.com").AllowCredentials();                              // Good
```
**Enforced by:** review; a test that sends `Origin: https://evil.example` and asserts no `Access-Control-Allow-Origin`.

**Doesn't apply when:** a truly public, unauthenticated API, which can use `*` without credentials.

**Source:** OWASP HTML5 Security Cheat Sheet, "Cross Origin Resource Sharing",
https://cheatsheetseries.owasp.org/cheatsheets/HTML5_Security_Cheat_Sheet.html#cross-origin-resource-sharing ;
Starlette `CORSMiddleware` source, https://github.com/encode/starlette/blob/master/starlette/middleware/cors.py

---

### SEC-12 · SHOULD · Return errors that reveal nothing internal, and log security events someone will act on
**Why:** Stack traces, SQL fragments and library versions in responses map your stack for an attacker. In the other
direction, A09:2025 (security logging and alerting failures) is how breaches go unnoticed for months: authorization
failures, token rejections and admin actions aren't logged, or are logged with secrets in them.

**Bad / good:** Bad: `return {"error": str(exc)}`, `app.UseDeveloperExceptionPage()` in production, logging the full
request including the `Authorization` header. Good: RFC 9457 problem details with a stable code and a correlation id;
structured security events (`authz.denied`, `auth.token_rejected`, `admin.role_changed`) with actor, resource, outcome
and source IP, no secrets or tokens; alerts on spikes in denials.

Leak detection that works: seed smoke tests and evals with a unique canary string in content and credentials fields,
and run a scheduled search of all service logs that fails on any hit. It catches the debug log line nobody reviewed.

The other half of A10:2025 is what the error does, not what it says: an exception in an authorization check, token
validation or policy lookup must deny, and a failure halfway through a change must roll back what it already did
(`handling-errors`, ERR-6 and ERR-10).

**Enforced by:** `scan_diff` hook (likely secrets in log calls); a canary log search; `instrumenting-code` (OBS-6).

**Doesn't apply when:** local development, where detailed errors are fine behind an environment check that can't be
enabled in production by configuration alone.

**Source:** OWASP Top 10:2025 A09 and A10; OWASP Logging Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html ;
OWASP Error Handling Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Error_Handling_Cheat_Sheet.html ; RFC 9457

---

### SEC-13 · SHOULD · Threat-model new services and new trust boundaries before building them
**Why:** Insecure design (A06:2025) can't be fixed by careful implementation: a webhook receiver without signature
verification, a multi-tenant cache keyed without the tenant, an agent given a shell. These are visible in a diagram
in thirty minutes and expensive to retrofit.

**Bad / good:** Bad: the first security question is asked in code review. Good: before building, a short section in the
design doc or ADR answers the four questions (what are we building, what can go wrong, what are we doing about it, did
we do a good job), walks each trust boundary with STRIDE, and lists the resulting controls as tests or tickets.

**Enforced by:** design review; a threat section in the design doc or ADR (`/standards:adr`).

**Doesn't apply when:** a change inside an existing boundary that adds no new input, sink, data class or privilege.

**Source:** OWASP Top 10:2025 A06; Threat Modeling Manifesto, https://www.threatmodelingmanifesto.org/ ; OWASP Threat
Modeling Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Threat_Modeling_Cheat_Sheet.html

---

### SEC-14 · MUST · Protect browser sessions: hardened cookies, a CSRF check on cookie-authenticated writes, a new session at login, and the code flow with PKCE
**Why:** The browser attaches your cookies to every request to your site, including requests another site triggers,
so a cookie-authenticated `POST` with no CSRF check can be forged from any page the user visits. A session cookie
without `HttpOnly` is readable by any injected script, and without `Secure` it crosses plain HTTP. A session id that
survives login lets an attacker who planted it beforehand share the logged-in session (fixation). Tokens kept in
`localStorage` or `sessionStorage` are readable by every script on the origin. For OAuth, RFC 9700 requires PKCE for
public clients and deprecates the implicit and password grants.

**Bad / good:**
```python
response.set_cookie("session", sid)        # Bad: script-readable, no Secure, the same id as before login

# Good: a fresh id at login, a hardened cookie, and a CSRF check on every cookie-authenticated write.
sid = await sessions.rotate(old=request.cookies.get("__Host-session"), user_id=user.id)   # revoke old, issue new
response.set_cookie("__Host-session", sid, httponly=True, secure=True, samesite="lax", path="/")

async def require_csrf(request: Request, session: Session = Depends(current_session)) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    sent = request.headers.get("X-CSRF-Token", "")
    if not hmac.compare_digest(sent.encode(), session.csrf_token.encode()):  # random per session, kept server-side
        raise HTTPException(status_code=403)
```
```csharp
builder.Services.AddAuthentication(CookieAuthenticationDefaults.AuthenticationScheme).AddCookie(o =>
{
    o.Cookie.Name = "__Host-session";
    o.Cookie.HttpOnly = true;
    o.Cookie.SecurePolicy = CookieSecurePolicy.Always;
    o.Cookie.SameSite = SameSiteMode.Lax;
});
builder.Services.AddAntiforgery(o => o.HeaderName = "X-CSRF-TOKEN");

// UseAntiforgery() rejects a bad token only on endpoints that bind a form; JSON endpoints check it themselves.
var api = app.MapGroup("/api").RequireAuthorization();
api.AddEndpointFilter(async (ctx, next) =>
    await ctx.HttpContext.RequestServices.GetRequiredService<IAntiforgery>().IsRequestValidAsync(ctx.HttpContext)
        ? await next(ctx)
        : TypedResults.Problem(statusCode: StatusCodes.Status403Forbidden));
```
- `SameSite=Lax` is defence in depth, not the CSRF control: sibling subdomains are same-site, and it does nothing for
  state changes on `GET`. Keep state changes off `GET`. Rejecting unsafe methods that arrive with
  `Sec-Fetch-Site: cross-site` (falling back to an `Origin` check) is a cheap second layer.
- The `__Host-` prefix makes the browser refuse the cookie unless it is `Secure`, has `Path=/` and no `Domain`, so a
  sibling subdomain can't plant or overwrite it.
- ASP.NET Core cookie authentication issues a new ticket at `SignInAsync`; don't carry `ISession` state across a login.
- Single-page apps: prefer a backend-for-frontend that holds the OAuth tokens server-side and gives the browser only the
  session cookie. Where a browser or mobile app is itself the OAuth client, use the authorization code flow with PKCE
  (`S256`), never the implicit grant, and rotate refresh tokens on use.

**Enforced by:** tests: a cookie-authenticated `POST` without the CSRF token gets 403; `Set-Cookie` carries `HttpOnly`,
`Secure` and `SameSite`; the session id differs before and after login; review for tokens in web storage.

**Doesn't apply when:** the API authenticates only with a bearer token in the `Authorization` header and never reads a
cookie. Browsers don't attach that header on their own, so CSRF doesn't apply; XSS still does.

**Source:** OWASP Cross-Site Request Forgery Prevention Cheat Sheet,
https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html ; OWASP Session
Management Cheat Sheet (cookie attributes, renewing the session id after login, no tokens in web storage),
https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html ; RFC 9700, OAuth 2.0 Security Best Current Practice (§2.1.1 PKCE, §2.1.2 implicit grant, §2.4 password grant),
https://www.rfc-editor.org/rfc/rfc9700 ; RFC 7636 (PKCE), https://www.rfc-editor.org/rfc/rfc7636 ; ASP.NET Core
antiforgery, https://learn.microsoft.com/aspnet/core/security/anti-request-forgery ; MDN, cookie prefixes,
https://developer.mozilla.org/docs/Web/HTTP/Reference/Headers/Set-Cookie#cookie_prefixes
