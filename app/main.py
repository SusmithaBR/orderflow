"""OrderFlow - order management REST API.

Products and orders with stock reservation, an order status state machine,
JWT authentication, request logging and Prometheus metrics.
"""
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import domain
from .db import Base, Order, OrderItem, Product, engine, get_db
from .security import USERS, verify_password

JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me-in-production-0001")
JWT_TTL_MIN = int(os.getenv("JWT_TTL_MIN", "30"))

log = logging.getLogger("orderflow")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

REQUESTS = Counter("orderflow_http_requests_total", "HTTP requests", ["method", "path", "status"])
LATENCY = Histogram("orderflow_http_request_seconds", "Request latency", ["path"])
ORDERS = Counter("orderflow_orders_total", "Orders by final action", ["action"])

app = FastAPI(title="OrderFlow", version="1.0.0")
Base.metadata.create_all(engine)
oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token")
DB = Annotated[Session, Depends(get_db)]


@app.middleware("http")
async def observe(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = route.path if route else "unmatched"
    REQUESTS.labels(request.method, path, response.status_code).inc()
    LATENCY.labels(path).observe(time.perf_counter() - start)
    return response


# ---------- auth ----------
def current_user(token: Annotated[str, Depends(oauth2)]) -> dict:
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token",
                            headers={"WWW-Authenticate": "Bearer"})
    return {"username": claims["sub"], "role": claims["role"]}


def require_admin(user: Annotated[dict, Depends(current_user)]) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin role required")
    return user


@app.post("/auth/token")
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    user = USERS.get(form.username)
    if not user or not verify_password(form.password, user["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad credentials")
    exp = datetime.now(UTC) + timedelta(minutes=JWT_TTL_MIN)
    token = jwt.encode({"sub": form.username, "role": user["role"], "exp": exp}, JWT_SECRET, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}  # nosec B105


# ---------- schemas ----------
class ProductIn(BaseModel):
    sku: str = Field(min_length=3, max_length=32, pattern=r"^[A-Z0-9-]+$")
    name: str = Field(min_length=1, max_length=120)
    price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    stock: int = Field(ge=0)


class ProductOut(ProductIn):
    id: int


class LineIn(BaseModel):
    product_id: int
    quantity: int = Field(gt=0, le=1000)


class OrderIn(BaseModel):
    customer: str = Field(min_length=1, max_length=120)
    items: list[LineIn] = Field(min_length=1, max_length=50)


class StatusIn(BaseModel):
    status: str


class OrderOut(BaseModel):
    id: int
    customer: str
    status: str
    total: Decimal
    items: list[LineIn]


def to_out(o: Order) -> OrderOut:
    return OrderOut(id=o.id, customer=o.customer, status=o.status, total=o.total,
                    items=[LineIn(product_id=i.product_id, quantity=i.quantity) for i in o.items])


# ---------- routes ----------
@app.get("/health")
def health(db: DB):
    db.execute(select(1))
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/products", response_model=ProductOut, status_code=201)
def create_product(body: ProductIn, db: DB, _: Annotated[dict, Depends(require_admin)]):
    if db.scalar(select(Product).where(Product.sku == body.sku)):
        raise HTTPException(status.HTTP_409_CONFLICT, "sku already exists")
    p = Product(**body.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return ProductOut(id=p.id, sku=p.sku, name=p.name, price=p.price, stock=p.stock)


@app.get("/products", response_model=list[ProductOut])
def list_products(db: DB, limit: int = 50, offset: int = 0):
    limit = max(1, min(limit, 200))
    rows = db.scalars(select(Product).order_by(Product.id).limit(limit).offset(offset))
    return [ProductOut(id=p.id, sku=p.sku, name=p.name, price=p.price, stock=p.stock) for p in rows]


@app.post("/orders", response_model=OrderOut, status_code=201)
def create_order(body: OrderIn, db: DB, _: Annotated[dict, Depends(current_user)]):
    lines = []
    order = Order(customer=body.customer)
    for line in body.items:
        product = db.get(Product, line.product_id)
        if not product:
            db.rollback()
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"product {line.product_id} not found")
        # Atomic conditional decrement: never oversells, even with concurrent requests.
        res = db.execute(update(Product)
                         .where(Product.id == product.id, Product.stock >= line.quantity)
                         .values(stock=Product.stock - line.quantity))
        if res.rowcount != 1:
            db.rollback()
            ORDERS.labels("rejected_stock").inc()
            raise HTTPException(status.HTTP_409_CONFLICT, f"insufficient stock for product {product.id}")
        order.items.append(OrderItem(product_id=product.id, quantity=line.quantity, unit_price=product.price))
        lines.append((Decimal(product.price), line.quantity))
    order.total = domain.order_total(lines)
    db.add(order)
    db.commit()
    db.refresh(order)
    ORDERS.labels("created").inc()
    log.info("order %s created for %s total=%s", order.id, order.customer, order.total)
    return to_out(order)


@app.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: DB, _: Annotated[dict, Depends(current_user)]):
    o = db.get(Order, order_id)
    if not o:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "order not found")
    return to_out(o)


@app.patch("/orders/{order_id}/status", response_model=OrderOut)
def change_status(order_id: int, body: StatusIn, db: DB, _: Annotated[dict, Depends(require_admin)]):
    o = db.get(Order, order_id)
    if not o:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "order not found")
    try:
        domain.check_transition(o.status, body.status)
    except domain.InvalidTransition as e:
        raise HTTPException(422, str(e))
    if body.status == "CANCELLED" and o.status in domain.RESERVING:
        for item in o.items:  # release reserved stock
            db.execute(update(Product).where(Product.id == item.product_id)
                       .values(stock=Product.stock + item.quantity))
    o.status = body.status
    db.commit()
    db.refresh(o)
    ORDERS.labels(body.status.lower()).inc()
    return to_out(o)
