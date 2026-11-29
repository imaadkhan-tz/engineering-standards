---
name: securing-boundaries
description: Use when writing or reviewing code that authenticates or authorizes callers, loads or changes records by id, accepts or parses external input or files, builds queries, commands or templates, fetches URLs, handles secrets, passwords, tokens, session cookies or crypto, sets CORS or rate limits, or gives an LLM tools, documents or user data.
---

# Securing boundaries

Most breaches in backend code are not clever. An endpoint loads an invoice by the id in the URL and
never asks whose invoice it is. A request body binds straight onto the ORM entity and someone sets
`is_admin`. A "fetch this URL" feature reads the cloud metadata service. An LLM with the service's
credentials does what a document told it to. Each of these passes every happy-path test, because the
test is written by the owner of the data. The aim is that every boundary decides, in code you can
point to, who the caller is, what they may touch, and what shape of input it accepts, and that a test
proves the "no" as well as the "yes".

## When to use
- Adding or changing an endpoint, handler, consumer or job that reads or writes data on behalf of a caller.
- Parsing request bodies, files, XML, YAML, archives, webhooks or third-party responses.
- Building SQL, shell commands, templates, file paths or URLs from anything external.
- Fetching a URL that a user, tenant or document supplied.
- Handling secrets, passwords, API keys, JWTs, HMAC signatures, encryption or random tokens.
- Setting session cookies, logging users in, adding a CSRF check, or wiring an OAuth or OIDC login flow.
- Configuring CORS, rate limits, error responses or security logging.
- Building an LLM feature: tool calling, agents, RAG, or model output that reaches code.
- Designing a new service or a change that adds a trust boundary.

## When not to use
- Validation shape and error mapping in general: `handling-errors` (ERR-5, ERR-6) covers the mechanics.
- Dependency and CI supply-chain risk: `managing-dependencies`.
- Tenant filters as a data-access pattern: `evolving-schemas` (DATA-10). This skill covers authorization around them.

## Process
1. **Map the boundary.** List every input to the change (path, query, body, headers, files, messages,
   third-party responses, model output) and every sink it reaches (SQL, shell, template, file system,
   outbound URL, deserializer, LLM tool). Done when each input-to-sink path is listed.
2. **Decide authorization per object.** For each resource the change reads or writes, write down who may
   do it (owner, tenant, role, scope) and where the check lives: in the query or straight after the load,
   never only on the route. Done when every id that comes from the caller is checked against the caller.
3. **Pin the input shape.** Parse each input into an explicit schema with unknown fields rejected and
   every size bounded; map to the entity yourself. Done when no request body binds to a persistence model
   and no entity is serialised out directly.
4. **Make every sink safe by construction.** Parameterised SQL, argument-list subprocess calls, autoescaping
   templates, safe loaders, allow-listed URLs with resolved-IP checks. Done when no sink receives a string
   built from input. See [references/input-and-injection.md](references/input-and-injection.md) and
   [references/ssrf.md](references/ssrf.md).
5. **Handle secrets and crypto with vetted primitives.** Secrets from a manager or workload identity;
   Argon2id for stored passwords; pinned JWT algorithms with issuer, audience and expiry checked;
   constant-time comparison. Done when the diff has no hand-rolled crypto and no secret in code, config or
   logs. See [references/secrets-and-crypto.md](references/secrets-and-crypto.md).
6. **For LLM features, keep the model on the proposing side.** Tools act with the end user's authority,
   output is validated before it reaches code, retrieval filters by the user's access. Done when an
   injected instruction in a document cannot cause an action the user couldn't take themselves. See
   [references/llm-features.md](references/llm-features.md).
7. **Prove the "no".** Write negative tests: another user's id returns 404, a user without the role gets
   403, an unknown field gets 422, a private-IP URL is refused, an expired or wrong-audience token is
   rejected. Done when each test fails if its check is removed.

## Rules
Ordered by impact. Full entries are in [references/rules.md](references/rules.md).

- SEC-1: Authorize every object, function and property access server-side, deny by default, with negative tests.
- SEC-2: Parse input into explicit, bounded schemas; never bind bodies to entities or serialise entities out.
- SEC-3: Keep data out of code paths: parameterised SQL, argument-list processes, autoescaped templates, safe deserializers and XML parsers.
- SEC-7: In LLM features the model proposes and code holding the user's authority disposes; treat model output as untrusted input.
- SEC-4: Fetch user-supplied URLs only through an allow-list that checks the resolved IP and every redirect.
- SEC-5: Load secrets from a secret manager or workload identity; scan for them and design for rotation.
- SEC-6: Delegate passwords to an IdP, or hash with Argon2id at OWASP parameters or stronger.
- SEC-9: Validate tokens with pinned algorithms and check issuer, audience and expiry.
- SEC-14: Protect browser sessions: `HttpOnly`/`Secure`/`SameSite` cookies, CSRF checks on cookie-authenticated writes, a new session at login, code flow with PKCE.
- SEC-10: Use vetted high-level crypto: AEAD, a CSPRNG, constant-time comparison, keys of at least 32 bytes.
- SEC-8: Rate-limit and set quotas per identity on every endpoint, tightest on expensive and enumerable ones.
- SEC-11: Allow CORS only for explicit origins; never reflect the request origin with credentials.
- SEC-12: Return errors that reveal nothing internal, and log security events in a form someone will act on.
- SEC-13: Threat-model new services and new trust boundaries before building them.

## Rationalizations to reject
| Excuse | Reality |
|---|---|
| "The user is authenticated." | Authentication says who they are. It says nothing about whether invoice 4812 is theirs. |
| "IDs are UUIDs, nobody can guess them." | IDs leak through URLs, logs, emails, referrers and other users. Unguessable is not authorized. |
| "The frontend only shows their own records." | The API is the boundary. Anyone can call it with curl. |
| "It's an internal service." | Internal networks get breached and SSRF makes "internal" reachable from outside. Authorize anyway. |
| "Binding the body to the entity saves a mapping class." | It also lets the caller set `role`, `tenant_id` and `price`. The mapping class is the security control. |
| "I escape the input before putting it in the query." | Escaping is per-dialect and per-context and gets missed once. Parameters can't be. |
| "pickle is fine, we only load our own files." | Until the file comes from a bucket, a cache or a queue someone else can write to. Use a data-only format. |
| "The `.env` file is only for dev." | It ends up in git, in the image, in CI logs. Use a secret manager locally too, or a gitignored file that's never the source of truth. |
| "The system prompt tells the model not to do that." | Prompt injection isn't solved by prompting. Anything the model can do, an attacker who controls its input can do. |
| "SameSite cookies make CSRF tokens unnecessary." | Sibling subdomains are same-site, older clients ignore it, and a `GET` that changes state is still exposed. Check a token. |
| "Rate limiting is the gateway's job." | Check that the gateway actually limits this route, per identity. Expensive endpoints need their own quota. |
| "Stack traces help clients debug." | They help attackers map your stack. Give a correlation id; keep the trace in logs. |

## Red flags
- `session.get(Model, id)`, `db.Find(id)`, `get_object_or_404(id)` followed by return or update with no owner or tenant check.
- Route-level `Depends(current_user)` / `[Authorize]` as the only check on a handler that takes an object id.
- `Model(**body.dict())`, `model_validate` into an ORM class, `[FromBody] Entity`, `return entity` from a controller.
- Request models without `extra="forbid"`; `str` and `list` fields with no `max_length`.
- f-strings, `%`, `+` or `.format` building SQL, including inside `text()`, `FromSqlRaw`, `ExecuteSqlRaw`.
- `shell=True`, `os.system`, `Process.Start("cmd", "/c " + input)`; `Template(user_string)`; `jinja2.Environment()` without autoescape.
- `pickle.loads`, `yaml.load` without `SafeLoader`, `jsonpickle`, `TypeNameHandling.Auto/All`, `BinaryFormatter`, `xml.etree` on untrusted XML.
- `requests.get(url)` / `httpx.get(url, follow_redirects=True)` / `HttpClient.GetAsync(url)` where `url` came from input or stored user data.
- `verify=False`, `ServerCertificateCustomValidationCallback = ... => true`.
- Secrets in code, tests, fixtures, `appsettings.json`, Dockerfiles, `.env` files tracked in git.
- `jwt.decode(token, key)` without `algorithms=`; `options={"verify_signature": False}`; `ValidateAudience = false`.
- `==` comparing signatures or tokens; `random` or `System.Random` for tokens; MD5/SHA-1 for anything security-related.
- `allow_origins=["*"]` with `allow_credentials=True`; `SetIsOriginAllowed(_ => true)` with `AllowCredentials()`.
- `set_cookie(...)` without `httponly=True, secure=True`; a cookie-authenticated `POST` with no CSRF check; the same session id before and after login; `localStorage.setItem("token", ...)`; `response_type=token`.
- An LLM tool that runs with the service's credentials; model output passed to SQL, shell, `eval`, a URL fetch or a file path.

## Evidence required
| Claim | Proof | Not sufficient |
|---|---|---|
| "Only owners can read it." | A test where user B requests user A's id and gets 404 (or 403), for read, update and delete. | The happy-path test as user A. |
| "Admins only." | A test where a non-admin calls the route and gets 403. | `[Authorize(Roles=...)]` in the diff. |
| "Mass assignment is blocked." | A test sending an extra privileged field and asserting 422 or no change. | "The schema doesn't have that field." |
| "No injection." | `ruff check --select S` / CA2100, CA3001 clean, and every sink shown to take parameters. | Input is "validated". |
| "SSRF is handled." | Tests for `127.0.0.1`, `169.254.169.254`, the IPv6 forms that embed it, a disallowed port, a DNS name resolving to a private IP, a redirect to one, and a slow body that hits the deadline. | A hostname regex. |
| "No secrets committed." | gitleaks (or equivalent) output on the branch, and push protection enabled. | Reading the diff. |
| "Tokens are validated." | Tests rejecting `alg: none`, a wrong audience, a wrong issuer and an expired token. | A valid token works. |
| "CSRF is handled." | A test where a cookie-authenticated `POST` without the token gets 403, and the session id changes at login. | `SameSite=Lax` on the cookie. |
| "The LLM can't exceed the user's rights." | A test where retrieved content instructs a tool call the user isn't allowed, and the call is refused. | The system prompt forbids it. |

## References
- [references/rules.md](references/rules.md): full rule entries with examples and exceptions. Open when applying or reviewing a rule.
- [references/authorization.md](references/authorization.md): object, function and property-level authorization patterns and negative tests. Open for any handler that takes an id or a role.
- [references/input-and-injection.md](references/input-and-injection.md): schemas, size bounds, SQL, shell, template, path, deserialization and XML. Open when parsing input or building any query, command or template.
- [references/secrets-and-crypto.md](references/secrets-and-crypto.md): secret delivery and rotation, password hashing, JWT validation, AEAD, CSPRNG, constant-time checks. Open when touching credentials, tokens or crypto. Browser sessions and CSRF are SEC-14 in rules.md.
- [references/ssrf.md](references/ssrf.md): safe server-side fetching of user-supplied URLs in Python and .NET. Open for webhooks, importers, previews or any outbound fetch of a stored or supplied URL.
- [references/llm-features.md](references/llm-features.md): tool privilege, output handling, RAG access control, prompt secrets and consumption bounds. Open when building anything that calls a model with tools, documents or user data.
