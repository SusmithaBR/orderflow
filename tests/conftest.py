import os

import pytest

os.environ["DATABASE_URL"] = "sqlite:///./test_orderflow.db"

from fastapi.testclient import TestClient

from app.db import Base, engine
from app.main import app


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def client():
    return TestClient(app)


def token(client, user, pw):
    r = client.post("/auth/token", data={"username": user, "password": pw})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin(client):
    return token(client, "admin", "admin-dev-pass")


@pytest.fixture
def clerk(client):
    return token(client, "clerk", "clerk-dev-pass")


@pytest.fixture
def product(client, admin):
    def make(sku="SKU-1", price="100.00", stock=10):
        r = client.post("/products", json={"sku": sku, "name": sku, "price": price, "stock": stock}, headers=admin)
        assert r.status_code == 201, r.text
        return r.json()
    return make
