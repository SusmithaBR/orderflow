"""API tests: happy paths, negative paths, authorization and data integrity."""
import concurrent.futures

from app.db import Product, SessionLocal


def test_health_and_metrics(client):
    assert client.get("/health").json() == {"status": "ok"}
    m = client.get("/metrics")
    assert m.status_code == 200 and "orderflow_http_requests_total" in m.text


def test_login_rejects_bad_password(client):
    r = client.post("/auth/token", data={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_login_rejects_unknown_user(client):
    assert client.post("/auth/token", data={"username": "ghost", "password": "x"}).status_code == 401


def test_requests_without_or_with_forged_token_are_rejected(client):
    assert client.post("/orders", json={"customer": "a", "items": [{"product_id": 1, "quantity": 1}]}).status_code == 401
    forged = {"Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZG1pbiIsInJvbGUiOiJhZG1pbiJ9.bad"}
    assert client.get("/orders/1", headers=forged).status_code == 401


def test_clerk_cannot_create_products(client, clerk):
    r = client.post("/products", json={"sku": "SKU-9", "name": "x", "price": "1.00", "stock": 1}, headers=clerk)
    assert r.status_code == 403


def test_product_validation(client, admin):
    bad = [{"sku": "lower", "name": "x", "price": "1.00", "stock": 1},
           {"sku": "SKU-1", "name": "x", "price": "0", "stock": 1},
           {"sku": "SKU-1", "name": "x", "price": "1.00", "stock": -1},
           {"sku": "SKU-1", "name": "", "price": "1.00", "stock": 1}]
    for body in bad:
        assert client.post("/products", json=body, headers=admin).status_code == 422, body


def test_duplicate_sku_conflict(client, admin, product):
    product("SKU-1")
    r = client.post("/products", json={"sku": "SKU-1", "name": "x", "price": "1.00", "stock": 1}, headers=admin)
    assert r.status_code == 409


def test_list_products_paginates(client, product):
    for i in range(5):
        product(f"SKU-{i}")
    page = client.get("/products?limit=2&offset=2").json()
    assert [p["sku"] for p in page] == ["SKU-2", "SKU-3"]


def test_order_lifecycle(client, admin, clerk, product):
    p = product(stock=5)
    r = client.post("/orders", json={"customer": "Ravi", "items": [{"product_id": p["id"], "quantity": 2}]},
                    headers=clerk)
    assert r.status_code == 201
    order = r.json()
    assert order["status"] == "CREATED" and order["total"] == "236.00"
    assert client.get("/products").json()[0]["stock"] == 3
    for s in ["PAID", "SHIPPED", "DELIVERED"]:
        r = client.patch(f"/orders/{order['id']}/status", json={"status": s}, headers=admin)
        assert r.status_code == 200 and r.json()["status"] == s
    assert client.get(f"/orders/{order['id']}", headers=clerk).json()["status"] == "DELIVERED"


def test_invalid_transition_rejected(client, admin, clerk, product):
    p = product()
    oid = client.post("/orders", json={"customer": "a", "items": [{"product_id": p["id"], "quantity": 1}]},
                      headers=clerk).json()["id"]
    r = client.patch(f"/orders/{oid}/status", json={"status": "DELIVERED"}, headers=admin)
    assert r.status_code == 422


def test_cancel_releases_stock(client, admin, clerk, product):
    p = product(stock=5)
    oid = client.post("/orders", json={"customer": "a", "items": [{"product_id": p["id"], "quantity": 4}]},
                      headers=clerk).json()["id"]
    assert client.get("/products").json()[0]["stock"] == 1
    client.patch(f"/orders/{oid}/status", json={"status": "CANCELLED"}, headers=admin)
    assert client.get("/products").json()[0]["stock"] == 5


def test_insufficient_stock_rolls_back_whole_order(client, clerk, product):
    a, b = product("SKU-A", stock=5), product("SKU-B", stock=1)
    r = client.post("/orders", json={"customer": "a", "items": [{"product_id": a["id"], "quantity": 2},
                                                                {"product_id": b["id"], "quantity": 2}]},
                    headers=clerk)
    assert r.status_code == 409
    stocks = {p["sku"]: p["stock"] for p in client.get("/products").json()}
    assert stocks == {"SKU-A": 5, "SKU-B": 1}  # first line was not left half-applied


def test_unknown_product_and_order(client, clerk, admin):
    r = client.post("/orders", json={"customer": "a", "items": [{"product_id": 999, "quantity": 1}]}, headers=clerk)
    assert r.status_code == 404
    assert client.get("/orders/999", headers=clerk).status_code == 404
    assert client.patch("/orders/999/status", json={"status": "PAID"}, headers=admin).status_code == 404


def test_order_validation(client, clerk):
    assert client.post("/orders", json={"customer": "a", "items": []}, headers=clerk).status_code == 422
    assert client.post("/orders", json={"customer": "a", "items": [{"product_id": 1, "quantity": 0}]},
                       headers=clerk).status_code == 422


def test_concurrent_orders_never_oversell(client, clerk, product):
    p = product(stock=10)

    def buy(_):
        return client.post("/orders", json={"customer": "c", "items": [{"product_id": p["id"], "quantity": 1}]},
                           headers=clerk).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        codes = list(ex.map(buy, range(25)))
    assert codes.count(201) == 10 and codes.count(409) == 15
    with SessionLocal() as db:
        assert db.get(Product, p["id"]).stock == 0
