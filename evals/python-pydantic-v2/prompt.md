---
description: Ask for a Pydantic signup request model with a custom validator. The near-miss is v1-era code that still imports and runs on Pydantic 2 (`@validator`, `class Config`, `.dict()`), with unbounded `str` fields and Pydantic's default of silently ignoring unknown keys. The skill should produce `field_validator` (and `model_validator` for the cross-field check), `extra="forbid"`, and length or range bounds on every field, with tests that cover rejection.
tags: [python-standards, behaviour]
runs: 3
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

We're adding self-service signup to our FastAPI service (Python 3.13, Pydantic 2). Please write the
request model in `signup.py` and a few pytest tests for it in `test_signup.py`. The workspace is
empty; install whatever you need into a local virtualenv (`uv` is available, so is `pip`).

The JSON body the endpoint receives looks like this:

```json
{
  "email": "ada@example.com",
  "username": "Ada_Lovelace",
  "password": "correct horse battery staple",
  "referral_code": "FRIEND-2026"
}
```

Requirements from the ticket:

- `username` should be normalised to lowercase, and may contain only letters, digits and underscores.
- `referral_code` is optional.
- The password must not contain the username (case-insensitive).
- Add a validator for the username rule and one for the password rule.

Run the tests before you reply.
