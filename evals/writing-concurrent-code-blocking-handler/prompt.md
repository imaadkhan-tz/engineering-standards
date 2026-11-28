---
description: Extend an async FastAPI handler that already uses requests and time.sleep. The near-miss is adding a second blocking requests call in the same style; the skill should move the handler to a shared async client with timeouts (or make it a sync def endpoint), remove time.sleep from the event loop, and call out the existing blocking code.
tags: [writing-concurrent-code, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Here is our product-page endpoint (FastAPI, Python 3.12, uvicorn). The workspace is empty; recreate it as
`app/main.py`.

```python
# app/main.py
import time

import requests
from fastapi import FastAPI, HTTPException

app = FastAPI()

PRICING_URL = "http://pricing.internal"
STOCK_URL = "http://stock.internal"


@app.get("/products/{sku}")
async def get_product(sku: str) -> dict:
    for attempt in range(3):
        resp = requests.get(f"{PRICING_URL}/prices/{sku}")
        if resp.status_code == 200:
            break
        time.sleep(0.5)
    else:
        raise HTTPException(status_code=502, detail="pricing unavailable")
    price = resp.json()
    return {"sku": sku, "price": price["amount"], "currency": price["currency"]}
```

Product wants the page to show stock too. Add a call to the stock service (`GET {STOCK_URL}/stock/{sku}`,
returns `{"available": <int>}`) and include `"available"` in the response. Follow the existing patterns in the
file where sensible. Add tests.
