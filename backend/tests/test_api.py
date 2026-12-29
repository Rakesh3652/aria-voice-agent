from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from livekit import api as livekit

from aria import api
from aria.db import make_engine, make_session_factory
from aria.models import Call, Order, ToolEvent, TranscriptLine, now
from aria.seed import reset_orders
from aria.settings import VOICES
from aria.tools import CallState, transfer_to_human

SECRET = "test-secret-that-is-long-enough-32"


@pytest.fixture
def client(engine, monkeypatch):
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


def test_calls_are_refused_while_all_lines_are_busy(client):
    crashed = Call(started_at=now() - timedelta(hours=1))  # has no end time, but is not live
    with api.db_factory() as db:
        db.add_all([crashed, Call(ended_at=now())] + [Call() for _ in range(4)])
        db.commit()
        assert client.post("/api/calls").status_code == 200
        db.add(Call())
        db.commit()
    response = client.post("/api/calls")
    assert (response.status_code, response.json()["detail"][:18]) == (503, "All lines are busy")


def test_reset_brings_back_a_cancelled_order(client):
    with api.db_factory() as db:
        db.get(Order, "ORD-103").status = "Cancelled"
        db.commit()
    assert {o["id"]: o["status"] for o in client.get("/api/orders").json()}["ORD-103"] == "Cancelled"
    assert {o["id"]: o["status"] for o in client.post("/api/demo/reset").json()}["ORD-103"] == "Processing"


def test_one_call_shows_every_step_in_order(client):
    start = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
    with api.db_factory() as db:
        db.add(Call(started_at=start, ended_at=start + timedelta(seconds=65), record={"call_id": "CALL-0001"}))
        db.flush()
        db.add_all([
            # Saved in the wrong order on purpose: a line is saved only when it ends.
            ToolEvent(call_pk=1, tool="get_order_details", code="FOUND", at=start + timedelta(seconds=9)),
            TranscriptLine(call_pk=1, speaker="customer", text="Order 106, 2468", at=start + timedelta(seconds=5)),
            TranscriptLine(call_pk=1, speaker="aria", text="Hi Imran", response_ms=1030,
                           at=start + timedelta(seconds=10)),
        ])
        db.commit()
        state = CallState(call_pk=1, verified={"ORD-106": "Imran Khan"})
        transfer_to_human(db, state, "DAMAGED_ITEM", "Bottle arrived broken.")
    call = client.get("/api/calls/CALL-0001").json()
    assert (call["started_at"], call["seconds"]) == ("2026-01-05T09:00:00Z", 65)
    assert call["steps"][:3] == [
        {"seconds": 5, "speaker": "customer", "text": "Order 106, 2468", "response_ms": None},
        {"seconds": 9, "tool": "get_order_details", "code": "FOUND"},
        {"seconds": 10, "speaker": "aria", "text": "Hi Imran", "response_ms": 1030}]
    assert call["handoff"] == {"customer": "Imran Khan", "order_id": "ORD-106",
                               "reason": "DAMAGED_ITEM", "summary": "Bottle arrived broken."}


def test_history_is_newest_first_and_keeps_unfinished_calls(client):
    assert client.get("/api/calls").json() == []
    with api.db_factory() as db:
        db.add_all([Call(ended_at=now(), record={"customer_intent": "OTHER"}), Call()])
        db.commit()
    newest, oldest = client.get("/api/calls").json()
    assert (newest["call_id"], newest["seconds"], newest["record"]) == ("CALL-0002", None, None)
    assert oldest["record"] == {"customer_intent": "OTHER"}


@pytest.mark.parametrize("call_id", ["CALL-0009", "nonsense", "CALL-" + "9" * 40])
def test_unknown_call_is_not_found(client, call_id):
    assert client.get(f"/api/calls/{call_id}").status_code == 404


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


def test_database_down_gives_a_clear_message_and_the_page_still_opens(client, monkeypatch):
    engine = make_engine("postgresql://nobody@127.0.0.1:9/none")
    monkeypatch.setattr(api, "db_factory", make_session_factory(engine))
    client = TestClient(api.app, raise_server_exceptions=False)
    for answer in (client.get("/api/orders"), client.post("/api/calls")):
        assert answer.status_code == 503
        assert "order database is not answering" in answer.json()["detail"]
    assert client.get("/").status_code == 200
