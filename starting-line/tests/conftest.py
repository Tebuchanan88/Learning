from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import clock, db
from app.config import Config
from app.main import create_app

HEADERS = {"X-Requested-With": "starting-line"}


@pytest.fixture(autouse=True)
def _clock():
    clock.reset()
    yield
    clock.reset()


@pytest.fixture
def make_client(tmp_path):
    """Build an app on a fresh data directory. password="" means loopback-only mode."""
    made = []

    def make(password: str = "", host: str = "127.0.0.1", headers: dict | None = HEADERS) -> TestClient:
        config = Config(data_dir=tmp_path, app_password=password, secret_key=b"test-secret", env_model="", fake_llm=True, cookie_secure=None, local_only=True)
        client = TestClient(create_app(config), client=(host, 50000), headers=headers or {}, base_url="http://127.0.0.1:8000")
        client.config = config
        made.append(client)
        return client

    yield make
    for client in made:
        client.close()


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture
def conn(client):
    """A direct connection to the same database, for arranging what Claude would have filed."""
    connection = db.connect(client.config.db_path)  # autocommit: each statement is saved at once
    yield connection
    connection.close()


@pytest.fixture
def started(client):
    """A client whose workspace is on route A."""
    r = client.put("/api/workspace", json={"route": "A", "product": "The rota tool for ward managers", "audience": "Sam, my sponsor", "date": "2027-02-01"})
    assert r.status_code == 200, r.text
    return client
