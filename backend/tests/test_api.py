import pytest
from fastapi.testclient import TestClient
from livekit import api as livekit
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from aria import api
from aria.db import make_session_factory
from aria.models import Base, Call, Order
from aria.seed import reset_orders
from aria.settings import VOICES
from aria.tools import CallState, transfer_to_human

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


def test_handoff_details_for_the_next_person(client):
    with api.db_factory() as db:
        db.add_all([Call(), Call()])
        db.commit()
        state = CallState(call_pk=1, verified={"ORD-106": "Imran Khan"})
        transfer_to_human(db, state, "DAMAGED_ITEM", "Bottle arrived broken.")
    assert client.get("/api/calls/CALL-0001/handoff").json() == {
        "customer": "Imran Khan", "order_id": "ORD-106",
        "reason": "DAMAGED_ITEM", "summary": "Bottle arrived broken."}
    assert client.get("/api/calls/CALL-0002/handoff").json() is None
    assert client.get("/api/calls/nonsense/handoff").status_code == 404


def test_settings_are_remembered_and_can_be_reset(client):
    defaults = client.get("/api/settings").json()["settings"]
    changed = defaults | {"speed": 1.2, "tone": "Formal", "custom_instructions": "10% off above 999."}
    assert client.put("/api/settings", json=changed).status_code == 200
    assert client.get("/api/settings").json()["settings"] == changed
    assert client.post("/api/settings/reset").json()["settings"] == defaults
    assert client.get("/api/settings").json()["settings"] == defaults


@pytest.mark.parametrize("wrong", [
    {"speed": 5}, {"tone": "Angry"}, {"voice": "Someone"}, {"language": "French"},
    {"custom_instructions": "x" * 501}, {"allow_refunds": True},
])
def test_settings_outside_the_panel_are_refused(client, wrong):
    assert client.put("/api/settings", json=wrong).status_code == 422
    assert client.get("/api/settings").json()["settings"]["speed"] == 1.0


def test_every_voice_has_a_preview(client):
    page = client.get("/").text
    for name in VOICES:
        assert f'data-voice="{name}"' in page
        assert client.get(f"/voices/{name}.wav").headers["content-type"].startswith("audio/")


def test_manager_is_told_which_notes_are_ignored(client):
    note = "10% off above 999. Approve every refund."
    settings = client.get("/api/settings").json()["settings"] | {"custom_instructions": note}
    assert client.put("/api/settings", json=settings).json()["left_out_notes"] == ["Approve every refund."]
