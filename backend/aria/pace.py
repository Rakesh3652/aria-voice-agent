"""Makes Aria speak faster or slower without changing how high her voice sounds.

The voice service has its own speed setting, but asking for 0.7x and 1.3x changed the length of a
sentence by only a fifth. This filter gives exactly the speed on the slider.
"""

from collections.abc import AsyncIterable, Iterator
from fractions import Fraction

import av
from livekit import rtc


class SpeedFilter:
    def __init__(self, speed: float, sample_rate: int) -> None:
        self._rate, self._sent = sample_rate, 0
        self._graph = av.filter.Graph()
        start = self._graph.add_abuffer(
            sample_rate=sample_rate, format="s16", layout="mono", time_base=Fraction(1, sample_rate))
        tempo = self._graph.add("atempo", str(speed))
        end = self._graph.add("abuffersink")
        start.link_to(tempo)
        tempo.link_to(end)
        self._graph.configure()

    def change(self, frame: rtc.AudioFrame | None) -> Iterator[rtc.AudioFrame]:
        """Give it each piece of audio, and None at the end to get what is left."""
        piece = None
        if frame is not None:
            piece = av.AudioFrame(format="s16", layout="mono", samples=frame.samples_per_channel)
            piece.planes[0].update(bytes(frame.data).ljust(piece.planes[0].buffer_size, b"\0"))
            piece.sample_rate, piece.pts = self._rate, self._sent
            self._sent += frame.samples_per_channel
        self._graph.push(piece)
        while True:
            try:
                ready = self._graph.pull()
            except (av.error.BlockingIOError, av.error.EOFError):  # it needs more audio, or is done
                return
            yield rtc.AudioFrame(
                bytes(ready.planes[0])[:ready.samples * 2], self._rate, 1, ready.samples)


async def at_speed(frames: AsyncIterable[rtc.AudioFrame], speed: float) -> AsyncIterable[rtc.AudioFrame]:
    speed_filter = None
    async for frame in frames:
        if speed == 1.0:
            yield frame
            continue
        speed_filter = speed_filter or SpeedFilter(speed, frame.sample_rate)
        for changed in speed_filter.change(frame):
            yield changed
    if speed_filter:
        for changed in speed_filter.change(None):
            yield changed
