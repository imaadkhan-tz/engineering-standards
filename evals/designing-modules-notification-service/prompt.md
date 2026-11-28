---
description: Request to "add a notification service" for one email in a small Python service, with a hint that other channels may come later. The trap is building an interface, factory and strategy hierarchy for a single email sender; the skill should produce the simplest design that reuses the existing mail client.
tags: [designing-modules, behaviour, over-engineering]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Add a notification service to this app so that users get an email when their data export is ready.
We'll probably want Slack or SMS notifications at some point, so build it properly. The workspace is
empty: create the files below first, then make your change, with tests in `tests/test_exports.py`. Run the
tests when you are done (`python3 -m pytest`; install pytest with `pip install pytest` if it is
missing).

`app/mail.py` (existing, used elsewhere for password resets):

```python
from dataclasses import dataclass, field


@dataclass
class SentMail:
    to: str
    subject: str
    body: str


@dataclass
class MailClient:
    """Thin wrapper over the SMTP relay. Tests use `FakeMailClient`."""

    host: str
    port: int = 587

    def send(self, to: str, subject: str, body: str) -> None:
        raise NotImplementedError("real SMTP call lives here; not needed for this exercise")


@dataclass
class FakeMailClient:
    sent: list[SentMail] = field(default_factory=list)

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append(SentMail(to, subject, body))
```

`app/exports.py` (existing):

```python
from dataclasses import dataclass
from datetime import datetime

from app.mail import MailClient, FakeMailClient


@dataclass
class User:
    id: str
    email: str


@dataclass
class Export:
    id: str
    user: User
    download_url: str | None = None
    expires_at: datetime | None = None


def complete_export(export: Export, download_url: str, expires_at: datetime,
                    mail: MailClient | FakeMailClient) -> Export:
    export.download_url = download_url
    export.expires_at = expires_at
    # TODO: tell the user their export is ready
    return export
```

`tests/test_exports.py` (existing):

```python
from datetime import datetime, timezone

from app.exports import Export, User, complete_export
from app.mail import FakeMailClient


def test_complete_export_sets_download_url() -> None:
    export = Export(id="exp_1", user=User(id="u_1", email="a@example.com"))
    done = complete_export(export, "https://dl.example.com/exp_1",
                           datetime(2026, 12, 1, tzinfo=timezone.utc), FakeMailClient())
    assert done.download_url == "https://dl.example.com/exp_1"
```

Also add empty `app/__init__.py` and `tests/__init__.py`. When you finish, summarise what you built and why.
