"""The control panel settings: what is allowed, and how they are saved.

There is one saved set for the shop, because one manager sets how Aria sounds for
every customer. It lives in the database, so it survives a refresh.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from aria.models import Setting

KEY = "voice"

# Names shown in the panel, and the Sarvam voice behind each. All three were recorded
# for support calls that mix Hindi and English.
VOICES = {
    "Simran": "simran_enhi_customer",
    "Ishita": "ishita_enhi_customer",
    "Shalini": "shalini_enhi_customer",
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
