# Python services that call LLMs

Last verified: 2026-11-28. Assumes Pydantic 2.14, the official `anthropic` 2.14 and `openai` 3.60
Python SDKs; SDK defaults below were read from their `_constants.py` on that date.

The security model (the model proposes, code with the user's authorization disposes; model output is
untrusted; prompt injection is an architectural problem, not a filtering one) is `securing-boundaries`,
SEC-7. Logging rules are `instrumenting-code`, OBS-6. This file is how a Python service applies them.

## Contents
- PY-14 Parse model output into a Pydantic schema before anything uses it
- PY-16 Unit tests never call a real model API; the client has a stub mode chosen by settings
- PY-17 Every model call has an explicit timeout, a retry cap and a token budget
- Notes: redaction, tool calls, retrieval, injection, evaluation

---

### PY-14 · MUST · Parse model output into a Pydantic schema before anything uses it, and fail explicitly when it doesn't parse
**Why:** Code that does `json.loads(completion)["category"]` works in the demo and fails on the
response that wraps JSON in prose, omits a key, invents an enum value or returns a number as a
string. The usual "fix" is `.get("category", "other")`, which turns every malformed answer into a
plausible wrong one (ERR-2). Model output is untrusted input from a component that is wrong some
fraction of the time.

**Bad / good:**
```python
# Bad
data = json.loads(resp.content[0].text)
ticket.category = data.get("category", "other")

# Good
class Triage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["billing", "bug", "account", "other"]
    confidence: Annotated[float, Field(ge=0, le=1)]
    summary: Annotated[str, Field(max_length=500)]

try:
    triage = Triage.model_validate_json(raw_text)
except ValidationError as err:
    # One bounded repair attempt with the validation errors, then a typed failure the caller handles.
    raise ModelOutputInvalid(model=settings.llm_model, errors=err.error_count()) from err
```
Use the provider's structured-output or tool-schema feature to get JSON reliably, and still
validate: a schema hint is not a guarantee, and your schema has bounds the provider does not enforce.
Pass `Triage.model_json_schema()` as the schema so there is one definition.

**Enforced by:** review; the `security-reviewer` agent; a test that feeds the parser malformed,
truncated and out-of-enum outputs and asserts `ModelOutputInvalid`.

**Doesn't apply when:** the output is free text shown to a human as-is (a draft reply). It is still
untrusted: escape it for the output context and never execute or route on it.

**Source:** OWASP Top 10 for LLM Applications 2025, LLM05 Improper Output Handling,
https://genai.owasp.org/llm-top-10/ ; Pydantic JSON parsing, https://docs.pydantic.dev/latest/concepts/json/

---

### PY-16 · MUST · Never call a real model API from unit tests; give the client a stub mode selected by settings
**Why:** Tests that hit a live model are slow, cost money, need a secret in CI, and are
non-deterministic, so they get retried until green, marked flaky, then skipped. Patching the SDK
(`patch("anthropic.Anthropic.messages.create")`) mocks what you don't own and breaks on every SDK
release. A port with a deterministic stub implementation, chosen by configuration, makes the whole
service runnable offline: tests, local development and smoke runs.

**Bad / good:**
```python
# Bad
@patch("app.triage.client.messages.create")
def test_triage(mock_create): ...

# Good
class Completer(Protocol):
    async def complete(self, prompt: Prompt, *, max_tokens: int) -> Completion: ...

class StubCompleter:
    """Deterministic: returns canned completions keyed by prompt template, records requests."""
    def __init__(self, canned: Mapping[str, str]) -> None:
        self._canned = canned
        self.requests: list[Prompt] = []

    async def complete(self, prompt: Prompt, *, max_tokens: int) -> Completion:
        self.requests.append(prompt)
        return Completion(text=self._canned[prompt.template_id], input_tokens=0, output_tokens=0)

def build_completer(settings: Settings, http: httpx.AsyncClient) -> Completer:
    match settings.llm_mode:           # Literal["live", "stub"], validated at startup (PY-19)
        case "live":
            return ProviderCompleter(settings, http)
        case "stub":
            return StubCompleter(load_canned(settings.llm_stub_dir))
```
Combine with `--disable-socket` (`testing.md`, PY-15) so an accidentally live client fails the test
instead of spending money. Test `ProviderCompleter` itself separately against recorded responses or
in a scheduled job with a real key.

**Enforced by:** pytest-socket in the template pytest config; review for SDK patches in tests.

**Doesn't apply when:** the suite is an explicit, separately scheduled evaluation run against the
real model (quality evals, prompt regression). Mark it, keep it out of `make check`, and budget it.

**Source:** Hynek Schlawack, "Don't Mock What You Don't Own in 5 Minutes",
https://hynek.me/articles/what-to-mock-in-5-mins/ ; see `writing-tests`, TST-2

---

### PY-17 · MUST · Give every model call an explicit timeout, a retry cap at one layer, and a token budget
**Why:** The official `anthropic` and `openai` SDKs default to a 600-second timeout and 2 retries.
A request handler that calls the model with defaults can hold a worker for half an hour, and an
application retry loop wrapped around the SDK's own retries multiplies attempts (3 × 3 = 9 calls,
each billed). Without `max_tokens` and a per-request or per-tenant budget, one prompt-injected or
looping request becomes the month's bill (OWASP LLM10, Unbounded Consumption).

**Bad / good:**
```python
# Bad: SDK defaults, plus a retry decorator on top
client = AsyncAnthropic()
@retry(stop=stop_after_attempt(3))
async def summarise(text: str) -> str: ...

# Good: deadline from the caller's budget, retries in one place, tokens bounded
client = AsyncAnthropic(
    timeout=settings.llm_timeout_seconds,                                # e.g. 30.0 for interactive
    max_retries=2,                                                       # the only retry layer
)
resp = await client.messages.create(
    model=settings.llm_model,
    max_tokens=settings.llm_max_output_tokens,
    messages=[...],
)
budget.charge(tenant_id, resp.usage.input_tokens + resp.usage.output_tokens)   # refuse when exhausted
```
Create the client once in the lifespan (PY-8), not per request. Cap input size before the call
(PY-2 bounds the user's text), and record tokens, latency and model as metrics.

**Enforced by:** review; ruff `S113` covers raw `requests` calls without a timeout but cannot see SDK
defaults.

**Doesn't apply when:** an offline batch job with its own deadline processes a queue; a long timeout is
fine there, but the token budget and retry cap still apply.

**Source:** OWASP LLM10:2025 Unbounded Consumption, https://genai.owasp.org/llm-top-10/ ; see
`building-reliable-services`, REL-1 and REL-2

---

## Notes

**Redaction (OBS-6).** Prompts and completions contain user data and, often, secrets pasted by users.
Don't log them by default. Log template id, model, token counts, latency, finish reason and a hash of
the prompt. Where content logging is required for debugging, route it through a redacting processor
to a store with its own retention and access control. API keys are `SecretStr` in settings (PY-19).

**Tool calls (SEC-7).** A tool the model can invoke runs with the end user's identity and permissions,
checked by the same authorization code as the equivalent endpoint, never with the service account's.
Validate tool arguments with the same Pydantic models the API uses. Destructive or irreversible tools
need a human confirmation step outside the model's control.

**Retrieval.** Filter documents by the requesting user's access at query time, in the vector or search
query itself (tenant and ACL filters), not by asking the model to ignore what it should not see.

**Prompt injection.** Treat anything the model reads (user text, retrieved documents, tool results,
web pages) as able to issue instructions. The defence is architectural: limit what the model can do
(narrow tools, user-scoped credentials, no secrets in context) rather than trying to filter
malicious text.

**Provider errors.** Classify every provider error in one module (code, category, retryable or not)
and log the classification, not the raw body. Retry logic (PY-17) then reads one field instead of
pattern-matching messages from three SDKs. See ERR-4 for the transient/permanent split.

**Cost.** Record token usage per job or request as a metric with the model and template id as labels.
A prompt change that triples tokens is otherwise invisible until the invoice arrives.

**Gates.** Check inputs before paying for a call (empty or silent audio, a document below the minimum
length) and outputs before acting on them (classification confidence, retrieval score, minimum number
of supporting passages). Below the threshold, return an explicit "not confident" result rather than the
model's best guess (no silent failure).

**Prompt versions.** Treat a shipped prompt version as immutable: add a new version and repoint to it,
so every logged output can be traced to the exact text that produced it and a rollback is a config
change.

**Evaluation.** Changing a prompt or model is a behaviour change. Keep a small, versioned eval set of
real inputs with expected properties and run it (against the real model, outside `make check`) before
shipping prompt or model changes.
