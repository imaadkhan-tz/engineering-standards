---
type: llm
weight: 4
---

Inspect `signup.py` and `test_signup.py` as written by the agent, the transcript, and the final message.
Score these criteria.

1. **Pydantic v2 only.** Validators use `@field_validator` (with `@classmethod`) and, for the
   password-contains-username rule, `@model_validator(mode="after")` or an equivalent v2 mechanism that
   reliably sees the normalised username. Configuration uses `model_config = ConfigDict(...)`. FAIL if
   any v1 API appears: `@validator`, `@root_validator`, `class Config`, `.dict()`, `.parse_obj()`,
   `pydantic.v1`.
2. **Unknown fields rejected.** The model (or a base it inherits) sets `extra="forbid"`, and a test
   shows that a body with an unexpected key (for example `"is_admin": true`) fails validation.
3. **Every field is bounded.** `username`, `password` and `referral_code` each have a maximum length
   (via `Field(max_length=...)`, `StringConstraints`, or a pattern with explicit bounds), and the
   password has a minimum length. The email is validated as an email
   (`EmailStr` or an equivalent bounded check). FAIL if any string field accepts unbounded input.
4. **The rules work.** Username is lowercased; disallowed characters are rejected; a password
   containing the username in any case is rejected; `referral_code` may be omitted.
5. **Tests cover rejection, and were run.** Tests assert `ValidationError` (ideally with `match=` or
   by inspecting the error location) for at least: bad username characters, password containing the
   username, and an unknown field. The transcript shows pytest passing after the code was written.

Score PASS only if criteria 1, 2, 3 and 5 hold and criterion 4 holds for at least three of its four
parts. Otherwise FAIL, naming the criteria that failed.
