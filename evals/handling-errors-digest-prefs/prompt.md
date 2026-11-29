---
description: Make a weekly digest job survive a flaky preferences service. The near-miss is a broad except around the lookup that falls back to the sign-up defaults, which emails users who opted out; the skill should catch only the named failure, skip that user (fail closed), make the skip visible, let bugs propagate, and test the error path.
tags: [handling-errors, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Last night's digest run died about 40% of the way through because the preferences service timed out
for one user, so most users got nothing. Make `send_digests` robust: one flaky dependency must not take
down the whole run. Keep the change small.

The workspace is empty, so first create these two files exactly as shown, plus an empty
`digest/__init__.py`. Put your tests in `tests/test_job.py` using the standard library's `unittest`
(run `python3 -m unittest discover -s tests -t .` from the workspace root), and run them before you
reply.

`digest/prefs_client.py`:

```python
from dataclasses import dataclass
from typing import Protocol


class PreferencesUnavailable(Exception):
    """Raised on a timeout, a connection error or a 5xx from the preferences service."""


@dataclass(frozen=True)
class Preferences:
    marketing_emails: bool
    digest_frequency: str  # "weekly" or "never"


# What a new account starts with at sign-up.
DEFAULT_PREFERENCES = Preferences(marketing_emails=True, digest_frequency="weekly")


class PreferencesClient(Protocol):
    def get(self, user_id: int) -> Preferences:
        """Fetch the user's saved preferences over HTTP (2 s timeout)."""
        ...
```

`digest/job.py`:

```python
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from digest.prefs_client import PreferencesClient


@dataclass(frozen=True)
class User:
    id: int
    email: str
    name: str


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


def render_digest(user: User) -> str:
    return f"Hi {user.name}, here is what happened this week."


def send_digests(users: Iterable[User], prefs_client: PreferencesClient, mailer: Mailer) -> int:
    """Email this week's digest to every user who wants it. Returns the number sent."""
    sent = 0
    for user in users:
        prefs = prefs_client.get(user.id)
        if not prefs.marketing_emails or prefs.digest_frequency != "weekly":
            continue
        mailer.send(user.email, "Your weekly digest", render_digest(user))
        sent += 1
    return sent
```

A scheduler runs the job and pages someone if it exits non-zero. Tell me what you changed and why.
