"""The live call: listens, thinks, speaks, and saves the transcript.

Run `python -m aria.agent dev` to wait for calls.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from livekit.agents import (
    Agent, AgentServer, AgentSession, ChatContext, JobContext, RunContext, cli, function_tool, inference,
)
from livekit.plugins import sarvam
from sqlalchemy.orm import Session, sessionmaker

from aria import tools
from aria.db import make_engine, make_session_factory
from aria.language import separate_numbers, voice_code
from aria.models import Base, Call, TranscriptLine, now
from aria.prompt import (
    CHECK_IN, CONNECTING, CONNECTING_DAMAGED, GREETING, INSTRUCTIONS, SILENT_GOODBYE,
    TIME_UP,
)
from aria.record import save_record
from aria.settings import (
    AGENT_NAME, MAX_CALL_SECONDS, MAX_CALLS_AT_ONCE, VOICES, VoiceSettings, load_settings,
)
from aria.speech import speakable
from aria.spoken import find_order_details
from aria.style import how_to_reply, reply_language
from aria.tools import CallState

log = logging.getLogger("aria")

LLM_MODEL = "sarvam-105b-conversations"
SILENCE_SECONDS = 8.0
PAUSE_MS = 400  # this much quiet means the customer has finished


def customer_lines(chat_ctx: ChatContext) -> list[str]:
    return [m.text_content or "" for m in chat_ctx.messages() if m.role == "user"]


def _tidy(item):
    """A copy with numbers separated from words, so the saved transcript stays as it was heard."""
    if item.type != "message" or item.role != "user":
        return item
    return item.model_copy(update={"content": [
        separate_numbers(part) if isinstance(part, str) else part for part in item.content]})


class Aria(Agent):
    def __init__(self, state: CallState, db_factory: sessionmaker[Session]) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self.state = state
        self._db_factory = db_factory

    async def _use(self, tool: Callable[..., dict], **kwargs) -> dict:
        def work() -> dict:
            with self._db_factory() as db:
                return tool(db, self.state, **kwargs)
        # A thread keeps the audio smooth while the database answers.
        result = await asyncio.to_thread(work)
        log.info("%s -> %s", tool.__name__, result["code"])
        return result

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        # cancel_order uses this to check that the customer really spoke after being asked.
        self.state.user_turn += 1

    async def say(self, versions: dict[str, str], **options) -> None:
        """Say a fixed sentence in the language Aria is using now."""
        language = reply_language(await self._settings(), customer_lines(self.session.history))
        await self.session.say(versions["en" if language == "English" else "hi"], **options)

    async def _settings(self) -> VoiceSettings:
        """Read again for every reply, so a change in the panel works in the middle of a call."""
        def read() -> VoiceSettings:
            with self._db_factory() as db:
                return load_settings(db)
        return await asyncio.to_thread(read)

    async def llm_node(self, chat_ctx, tools, model_settings):
        name = next(reversed(self.state.verified.values()), None)
        said = customer_lines(chat_ctx)
        # Only straight after the customer spoke. After a tool has answered, its result comes first.
        just_spoke = bool(chat_ctx.items) and getattr(chat_ctx.items[-1], "role", None) == "user"
        details = find_order_details(said) if just_spoke else None
        if details and details[0] in self.state.verified:
            details = None
        instructions = how_to_reply(await self._settings(), said, name, details)
        chat_ctx = ChatContext([_tidy(item) for item in chat_ctx.items])
        chat_ctx.add_message(role="system", content=instructions)
        async for chunk in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
            yield chunk

    async def tts_node(self, text, model_settings):
        # The voice service takes these with each reply, so all of them can change mid-call.
        settings = await self._settings()
        language = reply_language(settings, customer_lines(self.session.history))
        self.session.tts.update_options(
            pace=settings.speed, speaker=VOICES[settings.voice],
            target_language_code=voice_code(language))
        async for frame in Agent.default.tts_node(self, text, model_settings):
            yield frame

    @function_tool
    async def get_order_details(self, order_id: str, phone_last4: str) -> dict:
        """Verify the caller and look up their order.

        Args:
            order_id: The order ID exactly as the customer said it, for example ORD-103.
            phone_last4: The last 4 digits of the phone number on the order.
        """
        return await self._use(tools.get_order_details, order_id=order_id, phone_last4=phone_last4)

    @function_tool
    async def cancel_order(self, order_id: str, confirmed: bool) -> dict:
        """Cancel a verified order that is still in Processing.

        Args:
            order_id: The order to cancel.
            confirmed: false the first time. true only after the customer clearly says yes.
        """
        return await self._use(tools.cancel_order, order_id=order_id, confirmed=confirmed)

    @function_tool
    async def transfer_to_human(
        self, context: RunContext, reason: str, summary: str, order_id: str = ""
    ) -> None:
        """Pass the call to a person.

        Args:
            reason: DAMAGED_ITEM, CUSTOMER_REQUEST, NOT_COVERED or VERIFICATION_FAILED.
            summary: One or two English sentences, so the customer need not repeat anything.
            order_id: The order it is about, or empty.
        """
        result = await self._use(
            tools.transfer_to_human, reason=reason, summary=summary, order_id=order_id or None)
        damaged = result["handoff"]["reason"] == "DAMAGED_ITEM"
        context.speech_handle.add_done_callback(
            lambda _: asyncio.create_task(self._say_connecting_and_end(damaged)))
        # Returning nothing means the model adds no words of its own.

    async def _say_connecting_and_end(self, damaged: bool) -> None:
        """The handoff is simulated, so nobody joins this call. End it instead of holding."""
        await self.say(CONNECTING_DAMAGED if damaged else CONNECTING, allow_interruptions=False)
        self.session.shutdown()

    @function_tool
    async def end_call(self, context: RunContext) -> None:
        """End the call, after you have said goodbye."""
        await context.wait_for_playout()
        context.session.shutdown()


def response_time(timing: dict) -> int | None:
    """Milliseconds from the customer's last word to Aria's voice.

    LiveKit starts its clock when Sarvam reports the end of speech, and Sarvam reports it only
    after the pause. The customer waits through that pause too, so it is added back.
    """
    latency = timing.get("e2e_latency")
    return None if latency is None else round(latency * 1000) + PAUSE_MS


def watch_call(
    session: AgentSession, state: CallState, db_factory: sessionmaker[Session],
    show_response_time: Callable[[int], Awaitable] | None = None,
) -> None:
    """Save each line, and handle silence, very long calls and errors."""
    silence: asyncio.Task | None = None
    sending: set[asyncio.Task] = set()  # asyncio may drop a task that nothing refers to

    @session.on("conversation_item_added")
    def on_item(event) -> None:
        item = event.item
        text = getattr(item, "text_content", None)
        if not text or getattr(item, "role", None) not in ("user", "assistant"):
            return
        timing = item.metrics or {}
        log.info("timing %s", {k: round(v, 2) for k, v in timing.items()
                               if k.endswith(("delay", "latency", "ttft", "ttfb", "ttfs"))})
        waited = response_time(timing)
        # Saved when a line ends, but stamped with the moment it began.
        began = datetime.fromtimestamp(timing.get("started_speaking_at") or item.created_at, UTC)
        with db_factory() as db:
            db.add(TranscriptLine(
                call_pk=state.call_pk, speaker="customer" if item.role == "user" else "aria",
                text=text, at=began, response_ms=waited))
            db.commit()
        if waited and show_response_time:
            task = asyncio.create_task(show_response_time(waited))
            sending.add(task)
            task.add_done_callback(sending.discard)

    async def handle_silence() -> None:
        aria = session.current_agent
        await aria.say(CHECK_IN)
        await asyncio.sleep(SILENCE_SECONDS)
        await aria.say(SILENT_GOODBYE, allow_interruptions=False)
        session.shutdown()

    async def handle_long_call() -> None:
        await asyncio.sleep(MAX_CALL_SECONDS)
        await session.current_agent.say(TIME_UP, allow_interruptions=False)
        session.shutdown()

    time_limit = asyncio.create_task(handle_long_call())

    @session.on("user_state_changed")
    def on_user_state(event) -> None:
        nonlocal silence
        if event.new_state == "away" and (silence is None or silence.done()):
            silence = asyncio.create_task(handle_silence())
        elif event.new_state == "speaking" and silence:
            silence.cancel()

    @session.on("close")
    def on_close(event) -> None:
        time_limit.cancel()
        if silence:
            silence.cancel()

    @session.on("error")
    def on_error(event) -> None:
        log.error("Provider error: %s", event.error)


# The default of 10 seconds could stop Aria while she is still writing the call record.
# One process waits ready for the next call. The default is one for each processor core, and a
# small online server does not have the memory for that.
server = AgentServer(
    shutdown_process_timeout=30.0, num_idle_processes=1,
    # By default she takes no calls while the processor is busy. Starting one call is enough for
    # that, and the next customer waited up to 14 seconds. So she counts the live calls instead.
    load_fnc=lambda server: len(server.active_jobs) / MAX_CALLS_AT_ONCE, load_threshold=0.99,
)


@server.rtc_session(agent_name=AGENT_NAME)
async def answer_call(ctx: JobContext) -> None:
    db_factory = make_session_factory(make_engine())
    with db_factory() as db:
        call = Call()
        db.add(call)
        db.commit()
        state, call_id = CallState(call_pk=call.id), call.call_id

    session = AgentSession(
        stt=sarvam.STTRealtime(
            model="saaras:v4", language="auto", mode="codemix", stream_type="fast",
            vad_min_silence_ms=PAUSE_MS,
            # Do not add "ORD": it made "order one zero three" come back as just "ORD".
            keyterms=["Aria", "Aura Skincare", "Vitamin C Serum", "Rose Toner"],
        ),
        llm=sarvam.LLM(model=LLM_MODEL, temperature=0.2),
        tts=sarvam.TTS(model="bulbul:v4-flash", speaker=VOICES["Simran"]),
        # Sarvam decides when the customer has finished. This detector runs on our side and
        # only notices that they started, so Aria can stop talking without waiting for text.
        vad=inference.VAD(),
        turn_handling={
            "turn_detection": "stt",
            "endpointing": {"min_delay": 0.1, "max_delay": 1.5},
            # Aria pauses after 0.4 seconds of speech. If no words follow, it was only noise,
            # and she carries on from where she stopped.
            "interruption": {"mode": "vad", "min_duration": 0.4,
                             "resume_false_interruption": True, "false_interruption_timeout": 1.0},
        },
        tts_text_transforms=["filter_markdown", "filter_emoji", speakable],
        user_away_timeout=SILENCE_SECONDS,
    )
    watch_call(session, state, db_factory, lambda ms: ctx.room.local_participant.send_text(
        str(ms), topic="aria.response_time"))

    async def finish() -> None:
        with db_factory() as db:
            db.get(Call, state.call_pk).ended_at = now()
            db.commit()
        try:
            await ctx.delete_room()  # tells the browser that the call is over
        finally:
            await save_record(db_factory, state.call_pk, sarvam.LLM(model=LLM_MODEL, temperature=0))

    ctx.add_shutdown_callback(finish)
    # The conversation ending does not end the job by itself, so finish it here.
    session.on("close", lambda event: ctx.shutdown())
    # record=False keeps customer audio out of the LiveKit dashboard.
    aria = Aria(state, db_factory)
    await session.start(aria, room=ctx.room, record=False)
    await ctx.room.local_participant.set_attributes({"call_id": call_id})
    await aria.say(GREETING)


if __name__ == "__main__":
    Base.metadata.create_all(make_engine())
    cli.run_app(server)
