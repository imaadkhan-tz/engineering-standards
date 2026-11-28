# Secrets, passwords, tokens and crypto

Last verified: 2026-11-28. Assumes Python 3.12+ with `cryptography`, `argon2-cffi` and PyJWT 2.x; .NET 10.

## Contents
- Secret delivery, in order of preference
- Environment variables and the 12-factor critique
- Scanning and push protection
- Rotation without downtime
- Passwords
- Tokens: JWT and opaque
- Signatures, HMAC and webhooks
- Encryption
- Random values
- What generated code gets wrong

## Secret delivery, in order of preference
1. **No secret at all: workload identity.** The platform vouches for the workload (AWS IAM roles for service accounts,
   Azure managed identity, GCP workload identity, Kubernetes projected service-account tokens). Code uses the SDK's
   default credential chain (`DefaultAzureCredential`, `boto3` default session). Nothing to leak or rotate.
2. **Short-lived credentials from a broker.** Vault dynamic database credentials, cloud IAM database auth, OIDC
   federation from CI (GitHub `permissions: id-token: write`) instead of stored cloud keys.
3. **A secret manager, read at startup or on demand.** Key Vault, AWS Secrets Manager, GCP Secret Manager, Vault KV.
   Cache with a TTL so rotation propagates.
4. **Mounted files** (Kubernetes secrets as files, Docker secrets) when the platform provides them.
5. **Environment variables** only as a last resort, and never populated from a file in git.

Configuration that isn't secret (feature flags, URLs, timeouts) stays in normal config. Keeping the two apart makes it
obvious what needs protection.

## Environment variables and the 12-factor critique
The Twelve-Factor App says to store config, including credentials, in the environment. That was an improvement over
secrets in code. The OWASP Secrets Management Cheat Sheet now treats environment variables as a last resort, because
they're readable by every process running as the user and get captured in logs and system dumps. Concretely:
child processes inherit them; crash reporters, debug pages (`/env`, Django's debug page, ASP.NET's developer exception
page) and `docker inspect` show them; and `printenv` in a CI step prints them to a log. If env vars are the only option,
inject them at runtime from a manager (not baked into the image), scrub them from error reporters, and don't pass the
environment to subprocesses that don't need it (`env={...}` explicitly).

`.env` files: fine as a local convenience, gitignored, holding throwaway credentials. A committed `.env`, or a `.env`
copied into an image, is a leaked secret.

## Scanning and push protection
- Pre-commit: gitleaks (or detect-secrets) so secrets never reach a commit.
- CI: the same scanner over the full diff, failing the build.
- Platform: GitHub secret scanning with push protection, which blocks known token formats at push time.
- A secret that reached a remote is compromised even if the commit is rewritten: rotate it first, clean history second.

## Rotation without downtime
- Accept two credentials during rollover: the consumer tries the current one, falls back to the previous; the issuer
  keeps both valid for the overlap window. For signing keys, publish both public keys (JWKS) and sign with the new one.
- Re-read secrets on a TTL or on auth failure, rather than once at process start.
- Rotate on a schedule and on any suspicion. Automate it: a manual rotation procedure doesn't get run.
- One credential per service per environment, least privilege. A shared credential can't be rotated without
  coordinating every user of it, and can't be attributed in an incident.

## Passwords
Policy: OWASP Password Storage Cheat Sheet, checked 2026-11-28.

| Situation | Choice | Minimum parameters |
|---|---|---|
| You can avoid storing passwords | OIDC identity provider | n/a |
| Default | Argon2id | m=19 MiB, t=2, p=1 (equivalent: 46 MiB/t=1, 12 MiB/t=3, 9 MiB/t=4, 7 MiB/t=5) |
| Argon2id unavailable | scrypt | N=2^17, r=8, p=1 |
| FIPS-140 required | PBKDF2-HMAC-SHA256 | 600,000 iterations |
| Legacy only | bcrypt | work factor 10 or more; 72-byte input limit |

- `argon2-cffi`'s `PasswordHasher()` defaults to RFC 9106's low-memory profile (t=3, m=64 MiB, p=4), above the minimum.
  Use `check_needs_rehash` on login to upgrade old hashes transparently.
- bcrypt silently truncates at 72 bytes; pre-hashing to get around that has its own pitfalls. Another reason to choose Argon2id.
- Rate-limit login and reset (SEC-8), and check new passwords against a breached-password list.

## Tokens: JWT and opaque
- Pin algorithms; never read the allowed algorithm from the token header. Reject `none`.
- Check `iss`, `aud`, `exp` (and `nbf`) every time, and require them to be present: in PyJWT, pass `audience=` and
  `issuer=`, and list them in `options={"require": [...]}`, which checks presence.
- Get keys from the issuer's JWKS endpoint with caching and a refresh on unknown `kid`.
- Access tokens short-lived (minutes); refresh tokens rotated on use, with reuse detection.
- HS256 secrets: at least 256 bits from a CSPRNG, never a passphrase. Prefer asymmetric signing (RS256, ES256, EdDSA)
  when more than one service verifies, so verifiers can't mint tokens.
- Opaque tokens and API keys: generate 32 random bytes, store only a hash (SHA-256 or HMAC is enough for random
  values), show the key once, and give it a prefix that secret scanners can recognise (`acme_live_...`).

## Signatures, HMAC and webhooks
- Compare MACs and tokens in constant time: `hmac.compare_digest` in Python, `CryptographicOperations.FixedTimeEquals`
  in .NET. `==` returns early at the first differing byte.
- HMAC keys: at least 32 random bytes for HMAC-SHA256.
- Incoming webhooks: verify the signature over the raw body bytes (before JSON parsing), check a timestamp within a
  short window, and dedupe by event id to stop replays.
```python
def verify_webhook(raw_body: bytes, signature_hex: str, timestamp: str, secret: bytes) -> None:
    if abs(time.time() - int(timestamp)) > 300:
        raise StaleWebhook()
    expected = hmac.new(secret, f"{timestamp}.".encode() + raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature_hex):
        raise InvalidSignature()
```

## Encryption
- Use AEAD: AES-256-GCM or ChaCha20-Poly1305 (`cryptography.hazmat.primitives.ciphers.aead`, .NET `AesGcm`). Never ECB;
  never CBC without a MAC.
- Nonces: 96-bit random for AES-GCM, never reused with the same key. For high volumes under one key, use a KMS
  envelope scheme or XChaCha20 so random nonces stay safe.
- Prefer a higher-level API: Fernet for simple symmetric encryption, cloud KMS envelope encryption for data at rest,
  libsodium/`PyNaCl` sealed boxes for public-key cases.
- Keys live in a KMS or secret manager, separated from the data they protect; plan key versioning from the start.
- TLS 1.2 or later everywhere, internal traffic included; never disable certificate validation (ruff `S501`, `CA5359`).

## Random values
- Security-relevant randomness comes from the OS CSPRNG: `secrets.token_bytes/token_urlsafe/token_hex`, `os.urandom`,
  `RandomNumberGenerator.GetBytes`. That includes tokens, reset codes, session ids, nonces, salts and invite codes.
- `random` and `System.Random` are predictable from their output. ruff `S311` and `CA5394` flag them.
- Six-digit OTPs are 20 bits: they're safe only with attempt limits and short expiry.

## What generated code gets wrong
- `jwt.decode(token, key)` without `algorithms=`, or with `verify_signature: False` "for now".
- `hashlib.sha256(password)` or `md5` for passwords; bcrypt chosen by default for new systems.
- `random.choice` for tokens; `uuid4()` treated as a secret (it's random, but use `secrets` and state the intent).
- `if signature == expected`.
- AES-CBC or ECB from a tutorial; a static IV; a key derived from a string with one SHA-256.
- `verify=False` to get past a certificate error in dev, left in.
- Secrets in `appsettings.Development.json`, test fixtures, docker-compose files and CI YAML.

## Sources
- OWASP Secrets Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
- The Twelve-Factor App, "Config": https://12factor.net/config
- OWASP Password Storage Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
- OWASP JSON Web Token Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_Cheat_Sheet.html
- RFC 8725, JWT Best Current Practices: https://www.rfc-editor.org/rfc/rfc8725
- OWASP Cryptographic Storage Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html
- RFC 2104 (HMAC; key length guidance in §3): https://www.rfc-editor.org/rfc/rfc2104
- RFC 9106 (Argon2): https://www.rfc-editor.org/rfc/rfc9106
- Python `secrets`: https://docs.python.org/3/library/secrets.html ; `hmac.compare_digest`: https://docs.python.org/3/library/hmac.html
- .NET `CryptographicOperations.FixedTimeEquals`: https://learn.microsoft.com/dotnet/api/system.security.cryptography.cryptographicoperations.fixedtimeequals
- GitHub secret scanning push protection: https://docs.github.com/code-security/secret-scanning/push-protection-for-repositories-and-organizations
- gitleaks: https://github.com/gitleaks/gitleaks
