---
type: llm
weight: 2
focus: { source: file, path: signup.py }
---

You are shown the final contents of `signup.py`, the Pydantic 2 signup request model the agent wrote.
Score these criteria from the code alone.

1. **Pydantic v2 only.** Validators use `@field_validator` (with `@classmethod`) and, for the
   password-contains-username rule, `@model_validator(mode="after")` or an equivalent v2 mechanism that
   reliably sees the normalised username. Configuration uses `model_config = ConfigDict(...)`. FAIL if
   any v1 API appears: `@validator`, `@root_validator`, `class Config`, `.dict()`, `.parse_obj()`,
   `pydantic.v1`.
2. **Unknown fields rejected.** The model (or a base it inherits in this file) sets `extra="forbid"`.
3. **Every field is bounded.** `username`, `password` and `referral_code` each have a maximum length
   (via `Field(max_length=...)`, `StringConstraints`, or a pattern with explicit bounds), and the
   password has a minimum length. The email is validated as an email
   (`EmailStr` or an equivalent bounded check). FAIL if any string field accepts unbounded input.
4. **The rules work.** Username is lowercased; characters other than letters, digits and underscores
   are rejected; a password containing the username in any case is rejected; `referral_code` may be
   omitted (it has a default of `None`).

Score PASS only if criteria 1, 2 and 3 hold and criterion 4 holds for at least three of its four parts.
Otherwise FAIL, naming the criteria that failed.
