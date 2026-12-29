"""The control panel settings: what is allowed, and how they are saved.

There is one saved set for the shop, because one manager sets how Aria sounds for
every customer. It lives in the database, so it survives a refresh.
"""

import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from aria.models import Setting

KEY = "voice"

# The browser asks LiveKit for this name. The online Aria uses another one, so that a copy
# running on a laptop never picks up her calls.
AGENT_NAME = os.getenv("AGENT_NAME", "aria")

# Anyone can open the page, and every minute of a call costs money.
MAX_CALLS_AT_ONCE = 5
MAX_CALL_SECONDS = 600

# Names shown in the panel, and the Cartesia voice behind each. All three can mix Hindi and
# English in one sentence.
VOICES = {
    "Simran": "faf0731e-dfb9-4cfc-8119-259a79b27e12",
    "Ishita": "95d51f79-c397-46f9-b49a-23763d3eaa2d",
    "Shalini": "bec003e2-3cb3-429c-8468-206a393c67ad",
}


class VoiceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speed: float = Field(1.0, ge=0.7, le=1.3)
    tone: Literal["Friendly", "Formal", "Empathetic"] = "Friendly"
    voice: Literal["Simran", "Ishita", "Shalini"] = "Simran"
    language: Literal["Auto-detect", "English", "Hindi", "Hinglish"] = "Auto-detect"
    reply_length: Literal["Short", "Detailed"] = "Short"
    custom_instructions: str = Field("", max_length=500)


def load_settings(db: Session) -> VoiceSettings:
    saved = db.get(Setting, KEY)
    return VoiceSettings(**saved.value) if saved else VoiceSettings()


def save_settings(db: Session, settings: VoiceSettings) -> VoiceSettings:
    db.merge(Setting(key=KEY, value=settings.model_dump()))
    db.commit()
    return settings


def reset_settings(db: Session) -> VoiceSettings:
    return save_settings(db, VoiceSettings())
