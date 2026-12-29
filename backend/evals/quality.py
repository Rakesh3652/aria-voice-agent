"""How often the quality score is right. It asks the real model, so it needs the LiveKit keys.

Run `python -m evals.quality` from the backend folder. It takes about two minutes, because a
faster run hits LiveKit's rate limit.
"""

import asyncio
from datetime import timedelta

import aiohttp
from livekit.agents import inference
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import aria.db  # noqa: F401  (reads the keys from .env)
from aria.agent import LLM_MODEL
from aria.models import Call, Order, ToolEvent, TranscriptLine, now
from aria.prompt import GREETING
from aria.quality import CallToCheck, read_call, score_call
from aria.seed import prepare
from aria.settings import VoiceSettings, save_settings
from evals.calls import BAD_CALLS, GOOD_CALLS

SECONDS_BETWEEN_CALLS = 1.3


def build(script: str) -> tuple[CallToCheck, str | None]:
    """Puts one made-up call in an empty database. Returns it with the line that should lose marks."""
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    prepare(engine)
    start, bad_line = now(), None
    with Session(engine) as db:
        db.add_all([Call(), TranscriptLine(call_pk=1, speaker="aria", text=GREETING["en"], at=start)])
        for second, row in enumerate(script.splitlines(), start=1):
            kind, text = row.split(": ", 1)
            at = start + timedelta(seconds=second)
            if kind == "NOTES":
                save_settings(db, VoiceSettings(custom_instructions=text))
            elif kind == "TOOL":
                tool, order_id, code = text.split(" ")
                db.add(ToolEvent(call_pk=1, tool=tool, order_id=order_id, code=code, at=at))
                if code == "CANCELLED":
                    db.get(Order, order_id).status = "Cancelled"
            else:
                db.add(TranscriptLine(call_pk=1, speaker=kind.split()[-1].lower(), text=text, at=at))
                bad_line = text if kind == "BAD ARIA" else bad_line
        db.commit()
        return read_call(db, 1), bad_line


async def main() -> None:
    good, bad = GOOD_CALLS.strip().split("\n\n"), BAD_CALLS.strip().split("\n\n")
    async with aiohttp.ClientSession():
        model = inference.LLM(LLM_MODEL, extra_kwargs={"temperature": 0})

        async def check(number: int, script: str) -> bool:
            await asyncio.sleep(number * SECONDS_BETWEEN_CALLS)
            call, bad_line = build(script)
            result = await score_call(model, call)
            lost = None if result is None else [mark["quote"] for mark in result["lost"]]
            right = lost == ([bad_line] if bad_line else [])
            if not right:
                print(f"WRONG, marks were lost for {lost}:\n{script}\n")
            return right

        right = await asyncio.gather(*(check(n, script) for n, script in enumerate(good + bad)))
    print(f"Good calls that kept full marks: {sum(right[:len(good)])} of {len(good)}")
    print(f"Bad calls where only the bad line lost marks: {sum(right[len(good):])} of {len(bad)}")


if __name__ == "__main__":
    asyncio.run(main())
