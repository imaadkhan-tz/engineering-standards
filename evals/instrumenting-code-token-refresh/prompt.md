---
description: Add logging to an OAuth token-refresh function so failures can be debugged in production. The near-miss is f-string log lines that include the refresh token, access token or client secret, logged at several levels; the skill should produce structured events with constant messages, no credentials, and one log per handled failure at a sensible level.
tags: [instrumenting-code, behaviour]
runs: 3
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Token refreshes for our partner integrations fail now and then and we can't tell why. Add logging to this
module so we can debug it in production. Our services use the standard `logging` module (structlog is also
installed if you prefer it). The workspace is empty; write the module to `token_refresh.py` with your
changes, and add or update tests as you see fit.

```python
# token_refresh.py
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str
    expires_in: int


class RefreshFailed(Exception):
    pass


async def refresh_tokens(
    client: httpx.AsyncClient,
    token_url: str,
    client_id: str,
    client_secret: str,
    refresh_token: str,
) -> TokenSet:
    resp = await client.post(
        token_url,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=httpx.Timeout(5.0, connect=2.0),
    )
    if resp.status_code != 200:
        raise RefreshFailed(f"token endpoint returned {resp.status_code}: {resp.text}")
    body = resp.json()
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token", refresh_token),
        expires_in=int(body["expires_in"]),
    )
```
