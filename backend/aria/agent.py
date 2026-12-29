"""The live call: listens, thinks, speaks, and saves the transcript.

Run `python -m aria.agent dev` to wait for calls.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from livekit.agents import (
    Agent, AgentServer, AgentSession, APIConnectOptions, ChatContext, JobContext, RunContext,
    StopResponse, cli, function_tool, inference,
)
from livekit.agents.voice.agent_session import SessionConnectOptions
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from aria import tools
from aria.db import make_engine, make_session_factory
from aria.language import separate_numbers, voice_code
from aria.models import Base, Call, TranscriptLine, now
from aria.pace import at_speed
from aria.prompt import (
    CHECK_IN, CONNECTING, CONNECTING_DAMAGED, GREETING, INSTRUCTIONS, SILENT_GOODBYE,
    SORRY, TIME_UP,
)
from aria.record import save_record
from aria.settings import (
    AGENT_NAME, MAX_CALL_SECONDS, VOICES, VoiceSettings, load_settings,
)
from aria.speech import speakable
from aria.spoken import find_order_details
from aria.style import how_to_reply, reply_language
from aria.tools import CallState

log = logging.getLogger("aria")

# LiveKit runs these three for us, and its free plan includes $2.50 of them every month.
# When that is used up they stop until the next month. Nothing is ever charged.
STT_MODEL = "deepgram/nova-3"
LLM_MODEL = "google/gemma-4-31b-it"
TTS_MODEL = "cartesia/sonic-3.6"
SILENCE_SECONDS = 8.0
PAUSE_MS = 400  # this much quiet means the customer has finished
PROBLEM_SECONDS = 12.0  # the longest an apology may take
ANSWER_SECONDS = 10.0  # Aria usually needs 1 to 3 seconds. After this long, something is broken
# The usual settings keep trying for up to 46 seconds.
RETRY = APIConnectOptions(max_retry=2, retry_interval=0.5, timeout=5.0)
# Which part of the call is broken, for the record and for the message on the page.
BROKEN = {"stt_error": "hearing", "llm_error": "thinking", "tts_error": "speaking"}


def customer_lines(chat_ctx: ChatContext) -> list[str]:
    return [m.text_content or "" for m in chat_ctx.messages() if m.role == "user"]


def _tidy(item):
    """A copy with numbers separated from words, so the saved transcript stays as it was heard."""
    if item.type != "message" or item.role != "user":
        return item
    return item.model_copy(update={"content": [
        separate_numbers(part) if isinstance(part, str) else part for part in item.content]})


def asked_to_cancel(history: ChatContext) -> str | None:
    """The order, if Aria's last words asked whether to cancel one. She sometimes asks before using the tool."""
    last = next((m.text_content or "" for m in reversed(history.messages()) if m.role == "assistant"), "")
    orders = set(re.findall(r"ORD-\d+", last))
    question = re.search(r"(cancel|कैंसल|कैंसिल|रद्द)[^.!?।]*\?", last, re.IGNORECASE)
    return orders.pop() if question and len(orders) == 1 else None


class Aria(Agent):
    def __init__(self, state: CallState, db_factory: sessionmaker[Session]) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self.state = state
        self._db_factory = db_factory
        self._last_settings = VoiceSettings()
        self.has_words = True  # False while the model has not given any words for this reply
        self.report_problem: Callable[[str], None] = lambda part: None  # answer_call sets it

    async def _use(self, tool: Callable[..., dict], **kwargs) -> dict:
        def work() -> dict:
            with self._db_factory() as db:
                return tool(db, self.state, **kwargs)
        # A thread keeps the audio smooth while the database answers.
        try:
            result = await asyncio.to_thread(work)
        except SQLAlchemyError as error:
            log.error("The database did not answer: %s", error)
            self.report_problem("orders")
            raise StopResponse() from error  # so the model does not talk about it as well
        log.info("%s -> %s", tool.__name__, result["code"])
        return result

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        # cancel_order uses these to check that the customer really spoke after being asked.
        asked = asked_to_cancel(self.session.history)
        if asked in self.state.verified:
            self.state.pending_cancel = (asked, self.state.user_turn)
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
        try:
            self._last_settings = await asyncio.to_thread(read)
        except SQLAlchemyError as error:  # she can still talk with the settings she had
            log.error("The settings could not be read: %s", error)
        return self._last_settings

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
        self.has_words = False
        async for chunk in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
            self.has_words |= bool(chunk.delta and chunk.delta.content)
            yield chunk

    async def tts_node(self, text, model_settings):
        # Set again for each reply, so all of them can change mid-call.
        settings = await self._settings()
        language = reply_language(settings, customer_lines(self.session.history))
        self.session.tts.update_options(
            voice=VOICES[settings.voice], language=voice_code(language))
        frames = Agent.default.tts_node(self, text, model_settings)
        async for frame in at_speed(frames, settings.speed):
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

    Deepgram gives the moment the last word ended, and LiveKit starts its clock there. So the
    pause that tells us the customer has finished is already part of the time.
    """
    latency = timing.get("e2e_latency")
    return None if latency is None else round(latency * 1000)


def watch_call(
    session: AgentSession, state: CallState, db_factory: sessionmaker[Session],
    show_response_time: Callable[[int], Awaitable] | None = None,
    show_problem: Callable[[str], Awaitable] | None = None,
) -> Callable[[str], None]:
    """Save each line, and handle silence, very long calls and errors.

    Returns the function to call when a part of the call has broken. It ends the call.
    """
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
    waiting: asyncio.Task | None = None
    waiting_since = waited_before = 0.0
    greeted = False

    async def wait_for_answer(seconds: float) -> None:
        await asyncio.sleep(seconds)
        log.error("No answer after %s seconds", ANSWER_SECONDS)
        report_problem("speaking" if session.current_agent.has_words else "thinking")

    @session.on("agent_state_changed")
    def on_aria_state(event) -> None:
        """A service can also go silent without an error, so time how long Aria keeps the customer waiting.

        The time adds up until she speaks. A customer who asks "hello?" makes her start again, and
        a clock that also started again would never run out.
        """
        nonlocal waiting, waiting_since, waited_before, greeted
        if waiting:
            waiting.cancel()
            waiting = None
            waited_before += time.monotonic() - waiting_since
        if event.new_state == "speaking":
            waited_before, greeted = 0.0, True
        elif event.new_state == "thinking" or not greeted:
            waiting_since = time.monotonic()
            waiting = asyncio.create_task(wait_for_answer(max(0.0, ANSWER_SECONDS - waited_before)))

    @session.on("user_state_changed")
    def on_user_state(event) -> None:
        nonlocal silence
        if event.new_state == "away" and (silence is None or silence.done()):
            silence = asyncio.create_task(handle_silence())
        elif event.new_state == "speaking" and silence:
            silence.cancel()

    @session.on("close")
    def on_close(event) -> None:
        for task in (time_limit, silence, waiting):
            if task:
                task.cancel()

    async def handle_problem(part: str) -> None:
        """Tell the customer on the page and, if Aria still has a voice, in words. Then end the call."""
        if silence:
            silence.cancel()
        try:
            async with asyncio.timeout(PROBLEM_SECONDS):
                if show_problem:
                    await show_problem(part)
                await session.interrupt(force=True)  # whatever she was saying no longer helps
                if part != "speaking":
                    await session.current_agent.say(SORRY, allow_interruptions=False)
        except Exception as error:  # the voice may be broken as well, and the call must still end
            log.error("The apology could not be given: %r", error)
        session.shutdown(drain=False)

    def report_problem(part: str) -> None:
        if state.problem is None:  # one broken service reports many errors
            state.problem = part
            task = asyncio.create_task(handle_problem(part))
            sending.add(task)
            task.add_done_callback(sending.discard)

    @session.on("error")
    def on_error(event) -> None:
        log.error("Provider error: %s", event.error)
        if not event.error.recoverable:  # it was already tried again, see RETRY
            report_problem(BROKEN[event.error.type])

    return report_problem


# The default of 10 seconds could stop Aria while she is still writing the call record.
# One process waits ready for the next call, which is enough for a small demo.
server = AgentServer(shutdown_process_timeout=30.0, num_idle_processes=1)


@server.rtc_session(agent_name=AGENT_NAME)
async def answer_call(ctx: JobContext) -> None:
    db_factory = make_session_factory(make_engine())
    with db_factory() as db:
        call = Call()
        db.add(call)
        db.commit()
        state, call_id = CallState(call_pk=call.id), call.call_id

    session = AgentSession(
        # "hi" also writes down English and Hinglish correctly. "multi" sounds like the better
        # choice, but it turned a short "haan ji" into Arabic letters.
        stt=inference.STT(STT_MODEL, language="hi", extra_kwargs={
            "endpointing": PAUSE_MS, "keyterm": ["Aria", "Vitamin C Serum", "Rose Toner"]}),
        llm=inference.LLM(LLM_MODEL, extra_kwargs={"temperature": 0.2}),
        # Without the last option, LiveKit may answer in a stranger's voice when Cartesia is down.
        tts=inference.TTS(TTS_MODEL, voice=VOICES["Simran"], disable_system_default_fallback=True),
        # Deepgram decides when the customer has finished. This detector runs on our side and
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
        conn_options=SessionConnectOptions(
            stt_conn_options=RETRY, llm_conn_options=RETRY, tts_conn_options=RETRY,
            max_unrecoverable_errors=1000),  # watch_call ends the call, after an apology
    )
    aria = Aria(state, db_factory)
    aria.report_problem = watch_call(
        session, state, db_factory,
        lambda ms: ctx.room.local_participant.send_text(str(ms), topic="aria.response_time"),
        lambda part: ctx.room.local_participant.set_attributes({"problem": part}))

    async def finish() -> None:
        ended_at = now()
        try:
            await ctx.delete_room()  # tells the browser that the call is over
        finally:
            with db_factory() as db:
                db.get(Call, state.call_pk).ended_at = ended_at
                db.commit()
            model = inference.LLM(LLM_MODEL, extra_kwargs={"temperature": 0})
            await save_record(db_factory, state.call_pk, model, state.problem)

    ctx.add_shutdown_callback(finish)
    # The conversation ending does not end the job by itself, so finish it here.
    session.on("close", lambda event: ctx.shutdown())
    await ctx.connect()  # first, because a service can already fail while the session starts
    # record=False keeps customer audio out of the LiveKit dashboard.
    await session.start(aria, room=ctx.room, record=False)
    await ctx.room.local_participant.set_attributes({"call_id": call_id})
    if state.problem is None:
        await aria.say(GREETING)


if __name__ == "__main__":
    Base.metadata.create_all(make_engine())
    cli.run_app(server)
