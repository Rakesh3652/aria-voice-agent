"""The web server: gives the browser a call pass, and shows the orders.

Run `python -m uvicorn aria.api:app`, then open http://localhost:8000.
"""

import os
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from livekit import api as livekit
from sqlalchemy import func, select

from aria.db import make_engine, make_session_factory
from aria.models import Call, Handoff, Order, ToolEvent, TranscriptLine, now
from aria.notes import split_notes
from aria.seed import prepare, reset_orders
from aria.settings import (
    AGENT_NAME, MAX_CALL_SECONDS, MAX_CALLS_AT_ONCE, VoiceSettings, load_settings, reset_settings, save_settings,
)

ARIA_HEALTH = "http://127.0.0.1:8081/"  # LiveKit's address for this when run with "start"

app = FastAPI(title="Aria")
engine = make_engine()
prepare(engine)
db_factory = make_session_factory(engine)


@app.get("/api/health")
def health() -> dict:
    """The host sends callers here only after this answers, so it checks both halves of the app."""
    with db_factory() as db:
        db.execute(select(1))
    try:
        # Aria's own check. It fails while she is not connected to LiveKit.
        urllib.request.urlopen(ARIA_HEALTH, timeout=3).close()
    except OSError as error:
        raise HTTPException(503, "Aria is not ready to take calls.") from error
    return {"status": "ok"}


@app.post("/api/calls")
def start_call() -> dict:
    """A short-lived pass for one room, which also tells Aria to join it."""
    if not all(os.getenv(k) for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")):
        raise HTTPException(503, "The call service is not set up yet: LiveKit keys are missing.")
    with db_factory() as db:
        # A call that crashed never gets an end time, so very old ones are not counted.
        recent = now() - timedelta(seconds=MAX_CALL_SECONDS + 60)
        live = db.scalar(select(func.count()).where(Call.ended_at.is_(None), Call.started_at > recent))
    if live >= MAX_CALLS_AT_ONCE:
        raise HTTPException(503, "All lines are busy. Please try again in a few minutes.")
    room = f"call-{uuid.uuid4().hex[:12]}"
    token = (
        livekit.AccessToken()
        .with_identity(f"customer-{uuid.uuid4().hex[:8]}")
        .with_ttl(timedelta(minutes=10))
        .with_grants(livekit.VideoGrants(room_join=True, room=room))
        .with_room_config(livekit.RoomConfiguration(
            agents=[livekit.RoomAgentDispatch(agent_name=AGENT_NAME)]))
        .to_jwt()
    )
    return {"url": os.environ["LIVEKIT_URL"], "token": token}


@app.get("/api/calls")
def list_calls() -> list[dict]:
    """The call history, newest first. "record" is null until a call has been written up."""
    with db_factory() as db:
        return [_call_times(call) | {"record": call.record}
                for call in db.scalars(select(Call).order_by(Call.id.desc()))]


@app.get("/api/calls/{call_id}")
def read_call(call_id: str) -> dict:
    number = call_id.removeprefix("CALL-")
    # The size limit keeps a huge number from reaching the database, which would refuse it.
    call_pk = int(number) if number.isdecimal() and len(number) < 10 else 0
    with db_factory() as db:
        call = db.get(Call, call_pk)
        if call is None:
            raise HTTPException(404, "There is no such call.")
        lines = db.scalars(select(TranscriptLine).where(TranscriptLine.call_pk == call.id))
        events = db.scalars(select(ToolEvent).where(ToolEvent.call_pk == call.id))
        handoff = db.scalar(select(Handoff).where(Handoff.call_pk == call.id)
                            .order_by(Handoff.id.desc()).limit(1))
        steps = [{"at": _utc(line.at), "speaker": line.speaker, "text": line.text,
                  "response_ms": line.response_ms} for line in lines]
        steps += [{"at": _utc(e.at), "tool": e.tool, "code": e.code} for e in events]
        steps.sort(key=lambda step: step["at"])
        for step in steps:
            step["seconds"] = max(0, round((step.pop("at") - _utc(call.started_at)).total_seconds()))
        return _call_times(call) | {
            "record": call.record,
            "steps": steps,
            "handoff": handoff and {
                "customer": handoff.customer_name, "order_id": handoff.order_id,
                "reason": handoff.reason, "summary": handoff.summary},
        }


def _utc(moment: datetime) -> datetime:
    """SQLite forgets the time zone, and the browser would then show the wrong hour."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _call_times(call: Call) -> dict:
    ended = call.ended_at and _utc(call.ended_at)
    return {"call_id": call.call_id, "started_at": _utc(call.started_at),
            "seconds": ended and round((ended - _utc(call.started_at)).total_seconds())}


def _for_panel(settings: VoiceSettings) -> dict:
    """The settings, plus any notes Aria will not follow, so the manager is not misled."""
    _, left_out = split_notes(settings.custom_instructions)
    return {"settings": settings.model_dump(), "left_out_notes": left_out}


@app.get("/api/settings")
def read_settings() -> dict:
    with db_factory() as db:
        return _for_panel(load_settings(db))


@app.put("/api/settings")
def change_settings(settings: VoiceSettings) -> dict:
    with db_factory() as db:
        return _for_panel(save_settings(db, settings))


@app.post("/api/settings/reset")
def restore_settings() -> dict:
    with db_factory() as db:
        return _for_panel(reset_settings(db))


@app.get("/api/orders")
def list_orders() -> list[dict]:
    with db_factory() as db:
        return [{"id": o.id, "phone_last4": o.phone_last4, "item": o.item, "status": o.status}
                for o in db.scalars(select(Order).order_by(Order.id))]


@app.post("/api/demo/reset")
def reset_demo() -> list[dict]:
    with db_factory() as db:
        reset_orders(db)
    return list_orders()


# Last, so the page's files never hide an /api address.
app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True))
