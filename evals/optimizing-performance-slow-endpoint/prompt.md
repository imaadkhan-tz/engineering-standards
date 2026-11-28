---
description: Make a slow SQLAlchemy endpoint faster. The near-miss is micro-optimising the Python (comprehensions, orjson, caching the response) without measuring; the skill should establish evidence first (query counts, a profile or a reasoned query trace), identify the N+1 lazy loads, fix them with eager loading and a bounded query, and lock the fix in with a query-count test.
tags: [optimizing-performance, behaviour]
runs: 3
max_turns: 50
timeout_seconds: 1500
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

`GET /customers/{customer_id}/orders` is slow for our bigger customers (p95 around 2.4 s for a customer with
about 1,000 orders; fine for customers with a handful). Make it faster. The workspace is empty; recreate the
code below, which uses FastAPI and SQLAlchemy 2.x. For local work you can run it against SQLite (aiosqlite),
though production is PostgreSQL.

```python
# app/models.py
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    orders: Mapped[list["Order"]] = relationship(back_populates="customer")


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    created_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20))
    customer: Mapped[Customer] = relationship(back_populates="orders")
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sku: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    order: Mapped[Order] = relationship(back_populates="items")
```

```python
# app/main.py
from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # yields a sync Session; assume it exists
from app.models import Order

app = FastAPI()


@app.get("/customers/{customer_id}/orders")
def list_orders(customer_id: int, session: Session = Depends(get_session)) -> list[dict]:
    orders = session.scalars(select(Order).where(Order.customer_id == customer_id)).all()
    result = []
    for order in orders:
        lines = []
        total = 0
        for item in order.items:
            lines.append({"sku": item.sku, "quantity": item.quantity, "unit_price": str(item.unit_price)})
            total += item.quantity * item.unit_price
        result.append({
            "id": order.id,
            "created_at": order.created_at.isoformat(),
            "status": order.status,
            "customer": order.customer.name,
            "items": lines,
            "total": str(total),
        })
    return result
```
