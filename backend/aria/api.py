"""The web server: gives the browser a call pass, and shows the orders.

Run `python -m uvicorn aria.api:app`, then open http://localhost:8000.
"""

import os
import uuid
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from livekit import api as livekit
from sqlalchemy import select

from aria.agent import AGENT_NAME
from aria.db import make_engine, make_session_factory
from aria.models import Base, Handoff, Order
from aria.seed import reset_orders
from aria.settings import VoiceSettings, load_settings, reset_settings, save_settings

app = FastAPI(title="Aria")
engine = make_engine()
Base.metadata.create_all(engine)
db_factory = make_session_factory(engine)
with db_factory() as _db:
    if _db.scalar(select(Order).limit(1)) is None:
        reset_orders(_db)


@app.get("/")
def call_page() -> FileResponse:
    return FileResponse(Path(__file__).parent / "call.html")


@app.post("/api/calls")
def start_call() -> dict:
    """A short-lived pass for one room, which also tells Aria to join it."""
    if not all(os.getenv(k) for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")):
        raise HTTPException(503, "The call service is not set up yet: LiveKit keys are missing.")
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


@app.get("/api/calls/{call_id}/handoff")
def get_handoff(call_id: str) -> dict | None:
    """What the person taking over needs, or null when the call was not handed off."""
    number = call_id.removeprefix("CALL-")
    if not number.isdecimal():
        raise HTTPException(404, "There is no such call.")
    with db_factory() as db:
        handoff = db.scalar(select(Handoff).where(Handoff.call_pk == int(number))
                            .order_by(Handoff.id.desc()).limit(1))
        if handoff is None:
            return None
        return {"customer": handoff.customer_name, "order_id": handoff.order_id,
                "reason": handoff.reason, "summary": handoff.summary}


@app.get("/api/settings")
def read_settings() -> VoiceSettings:
    with db_factory() as db:
        return load_settings(db)


@app.put("/api/settings")
def change_settings(settings: VoiceSettings) -> VoiceSettings:
    with db_factory() as db:
        return save_settings(db, settings)


@app.post("/api/settings/reset")
def restore_settings() -> VoiceSettings:
    with db_factory() as db:
        return reset_settings(db)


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
