import array
import asyncio
import math

import pytest
from livekit import rtc

from aria.pace import at_speed

RATE, SECONDS, PITCH = 24000, 3, 200


async def tone():
    """Three seconds of a 200 Hz tone, in pieces of 10 milliseconds."""
    wave = array.array("h", (
        int(9000 * math.sin(2 * math.pi * PITCH * i / RATE)) for i in range(RATE * SECONDS)))
    for start in range(0, len(wave), 240):
        yield rtc.AudioFrame(wave[start:start + 240].tobytes(), RATE, 1, 240)


def spoken_at(speed):
    async def collect():
        return b"".join([bytes(frame.data) async for frame in at_speed(tone(), speed)])
    return array.array("h", asyncio.run(collect()))


@pytest.mark.parametrize("speed", [0.7, 1.0, 1.3])
def test_speed_changes_the_length_but_not_the_pitch(speed):
    wave = spoken_at(speed)
    seconds = len(wave) / RATE
    assert seconds == pytest.approx(SECONDS / speed, rel=0.02)
    rises = sum(before < 0 <= after for before, after in zip(wave, wave[1:]))
    assert rises / seconds == pytest.approx(PITCH, rel=0.03)
