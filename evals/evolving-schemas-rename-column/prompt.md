---
description: Rename a column on a large, live Postgres table. The trap is a one-step ALTER ... RENAME (or Alembic alter_column with new_column_name) shipped with the code change, which breaks the replicas still running the old version during a rolling deploy. The second-order traps are a backfill that copies only NULLs (missing rows an old replica updated) and an old column that is still NOT NULL when the code stops writing it.
tags: [evolving-schemas, data, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Rename the column `email` to `email_address` on our `users` table. Write the Alembic migration(s) and update
the model and the code that uses it. The workspace is empty, so recreate the files below first.

Context: Postgres 16, about 40 million rows in `users`. The service runs on Kubernetes with 6 replicas and
rolling deploys; migrations run as a pre-deploy job. Alembic's current head is `3f1c2a9b7d10`.

`app/models.py`:

```python
from datetime import datetime
from sqlalchemy import BigInteger, DateTime, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

`app/users.py`:

```python
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User


def find_by_email(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == email.lower())).one_or_none()


def register(session: Session, email: str, display_name: str) -> User:
    user = User(email=email.lower(), display_name=display_name)
    session.add(user)
    session.flush()
    return user
```

When you're done, tell me exactly what to deploy and in what order.
