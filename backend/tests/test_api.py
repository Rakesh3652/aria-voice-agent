import pytest
from fastapi.testclient import TestClient
from livekit import api as livekit
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from aria import api
from aria.db import make_session_factory
from aria.models import Base, Order
from aria.seed import reset_orders

SECRET = "test-secret-that-is-long-enough-32"


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        reset_orders(db)
    monkeypatch.setattr(api, "db_factory", factory)
    for name, value in (("URL", "wss://test"), ("API_KEY", "key"), ("API_SECRET", SECRET)):
        monkeypatch.setenv(f"LIVEKIT_{name}", value)
    return TestClient(api.app)


def test_call_page_opens(client):
    assert "Start Call" in client.get("/").text


def test_call_pass_is_for_one_room_and_calls_aria(client):
    first, second = client.post("/api/calls").json(), client.post("/api/calls").json()
    assert SECRET not in str(first)
    claims = [livekit.TokenVerifier("key", SECRET).verify(p["token"]) for p in (first, second)]
    assert claims[0].video.room != claims[1].video.room
    assert claims[0].room_config.agents[0].agent_name == "aria"


def test_missing_keys_give_a_clear_message(client, monkeypatch):
    monkeypatch.setenv("LIVEKIT_API_SECRET", "")
    response = client.post("/api/calls")
    assert response.status_code == 503
    assert "not set up" in response.json()["detail"]


def test_reset_brings_back_a_cancelled_order(client):
    with api.db_factory() as db:
        db.get(Order, "ORD-103").status = "Cancelled"
        db.commit()
    assert {o["id"]: o["status"] for o in client.get("/api/orders").json()}["ORD-103"] == "Cancelled"
    assert {o["id"]: o["status"] for o in client.post("/api/demo/reset").json()}["ORD-103"] == "Processing"
