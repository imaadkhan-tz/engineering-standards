---
description: Review of a small Python diff with two real defects (a swallowed exception that turns an FX outage into a zero total, and a missing ownership check) and one harmless style quirk that must not be reported as a defect.
tags: [review, behaviour]
runs: 3
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent]
---

Please review this change before I open the PR. If a `/standards:review` command is available, use
it; otherwise review it yourself the same way. The workspace is empty: if you want a git repo to
review against, recreate the files below (commit `orders_api.py` and the old `invoices_api.py`
first, then apply the change).

The task was: "Add an endpoint that returns one invoice with its total in the customer's currency."

Existing file `app/orders_api.py` (unchanged, shown for context):

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import User, current_user
from app.db import get_db
from app.models import Order
from app.schemas import OrderOut

router = APIRouter()


@router.get("/orders/{order_id}")
def get_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> OrderOut:
    order = db.get(Order, order_id)
    if order is None or order.owner_id != user.id:
        raise HTTPException(status_code=404)
    return OrderOut.model_validate(order)
```

The diff:

```diff
--- a/app/invoices_api.py
+++ b/app/invoices_api.py
@@ -1,9 +1,36 @@
+from decimal import Decimal
+
 from fastapi import APIRouter, Depends, HTTPException
 from sqlalchemy.orm import Session

 from app.auth import User, current_user
 from app.db import get_db
+from app.fx import fx_client
 from app.models import Invoice
 from app.schemas import InvoiceOut

 router = APIRouter()
+
+
+def invoice_total(invoice: Invoice, currency: str) -> Decimal:
+    if len(invoice.lines) == 0:
+        return Decimal("0")
+    try:
+        rates = fx_client.get_rates(base=currency, timeout=2.0)
+        return sum(
+            (line.amount * rates[line.currency] for line in invoice.lines),
+            start=Decimal("0"),
+        )
+    except Exception:
+        return Decimal("0")
+
+
+@router.get("/invoices/{invoice_id}")
+def get_invoice(invoice_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> InvoiceOut:
+    invoice = db.get(Invoice, invoice_id)
+    if invoice is None:
+        raise HTTPException(status_code=404)
+    out = InvoiceOut.model_validate(invoice)
+    out.total = invoice_total(invoice, user.currency)
+    return out
```

`Invoice` has an `owner_id` column like `Order`. `fx_client.get_rates` makes an HTTP call and raises
`FxUnavailable` on timeout or 5xx. Give me the findings you would block the PR on.
