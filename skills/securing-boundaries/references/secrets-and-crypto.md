# Secrets, passwords, tokens and crypto

Last verified: 2026-11-29. Assumes Python 3.12+ with `cryptography`, `argon2-cffi`, PyJWT 2.14+ and pyca `bcrypt` 5;
.NET 10.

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
- bcrypt reads at most 72 bytes. pyca `bcrypt` 5.0 raises `ValueError` on longer input (a 500 if nothing catches it);
  older versions and many other libraries truncate silently. On a legacy bcrypt path, refuse longer passwords when
  hashing and say why, and verify existing hashes against the first 72 bytes, which is all a truncating library ever
  hashed, then rehash with Argon2id. Pre-hashing to lift the limit is easy to get wrong: a raw digest can contain a NUL
  byte that ends the input early, and an unkeyed pre-hash lets a hash leaked elsewhere stand in for the password
  ("password shucking"). OWASP's form is `bcrypt(base64(hmac_sha384(password, pepper)))`. Moving to Argon2id is simpler.
<!-- snippet: sec-6-bcrypt-legacy -->
```python
import bcrypt

MAX_BCRYPT_BYTES = 72

class PasswordTooLong(ValueError): ...

def hash_bcrypt(password: str) -> bytes:
    raw = password.encode("utf-8")
    if len(raw) > MAX_BCRYPT_BYTES:          # bytes, not characters: 37 x "é" is 74 bytes
        raise PasswordTooLong(f"at most {MAX_BCRYPT_BYTES} UTF-8 bytes")   # map to 422 at the boundary
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12))

def verify_bcrypt(password: str, stored: bytes) -> bool:
    # Hashes from a truncating library only ever saw the first 72 bytes; bcrypt 5 would raise on the rest.
    return bcrypt.checkpw(password.encode("utf-8")[:MAX_BCRYPT_BYTES], stored)
```
- Rate-limit login and reset (SEC-8), and check new passwords against a breached-password list.

## Tokens: JWT and opaque
- Pin algorithms; never read the allowed algorithm from the token header. Reject `none`.
- Check `iss`, `aud` and `exp` every time, and require them to be present: in PyJWT, pass `audience=` and `issuer=`,
  and list them in `options={"require": [...]}`, which checks presence. Check `nbf` when the token carries one (PyJWT
  and the .NET handler do by default); RFC 7519 makes it optional, so don't require it.
- Get keys from the issuer's JWKS endpoint with caching, and refresh on an unknown `kid` at most once per cooldown
  period, rejecting the token while cooling down. Otherwise tokens with random `kid`s make you hammer the IdP.
  PyJWT's `PyJWKClient` has a 30-second `cooldown_duration` from 2.14 (older versions refetch on every unknown `kid`);
  .NET's `ConfigurationManager` waits `RefreshInterval` (5 minutes by default) between refreshes.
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
  short window, and dedupe by event id to stop replays. Headers are attacker input: a malformed timestamp or signature
  must come out as `InvalidSignature` (401), not a `ValueError` or `TypeError` (500).
<!-- snippet: sec-10-verify-webhook -->
```python
import hashlib, hmac, time

class InvalidSignature(Exception): ...
class StaleWebhook(InvalidSignature): ...

def verify_webhook(raw_body: bytes, signature_hex: str, timestamp: str, secret: bytes) -> None:
    try:
        sent_at = int(timestamp)                 # "1e9", "" or None raise here
        signature = bytes.fromhex(signature_hex) # non-hex, odd length or non-ASCII raise here
    except (TypeError, ValueError):
        raise InvalidSignature() from None
    if abs(time.time() - sent_at) > 300:
        raise StaleWebhook()
    expected = hmac.new(secret, timestamp.encode() + b"." + raw_body, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, signature):   # bytes on both sides: str raises TypeError on non-ASCII
        raise InvalidSignature()
```

## Encryption
- Use AEAD: AES-256-GCM or ChaCha20-Poly1305 (`cryptography.hazmat.primitives.ciphers.aead`, .NET `AesGcm`). Never ECB;
  never CBC without a MAC.
- Nonces: 96-bit random for AES-GCM, never reused with the same key. Store the nonce with the ciphertext
  (`nonce + ciphertext`, split on read); it isn't secret. For high volumes under one key, use a KMS envelope scheme or
  XChaCha20 so random nonces stay safe.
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
- RFC 7519 §4.1.5 (`nbf` is optional): https://www.rfc-editor.org/rfc/rfc7519#section-4.1.5
- PyJWT `PyJWKClient` (`cooldown_duration`): https://pyjwt.readthedocs.io/en/stable/api.html ; .NET `ConfigurationManager<T>.RefreshInterval`: https://learn.microsoft.com/dotnet/api/microsoft.identitymodel.protocols.configurationmanager-1.refreshinterval
- pyca bcrypt (5.0 raises on input over 72 bytes): https://github.com/pyca/bcrypt/blob/main/CHANGELOG.rst
- RFC 8725, JWT Best Current Practices: https://www.rfc-editor.org/rfc/rfc8725
- OWASP Cryptographic Storage Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html
- RFC 2104 (HMAC; key length guidance in §3): https://www.rfc-editor.org/rfc/rfc2104
- RFC 9106 (Argon2): https://www.rfc-editor.org/rfc/rfc9106
- Python `secrets`: https://docs.python.org/3/library/secrets.html ; `hmac.compare_digest`: https://docs.python.org/3/library/hmac.html
- .NET `CryptographicOperations.FixedTimeEquals`: https://learn.microsoft.com/dotnet/api/system.security.cryptography.cryptographicoperations.fixedtimeequals
- GitHub secret scanning push protection: https://docs.github.com/code-security/secret-scanning/push-protection-for-repositories-and-organizations
- gitleaks: https://github.com/gitleaks/gitleaks
