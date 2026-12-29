"""A whole call by text, with a scripted stand-in for the language model."""

import asyncio
import json

import pytest
from livekit.agents import AgentSession, llm
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

from aria import agent
from aria.db import make_session_factory
from aria.models import Base, Call, Handoff, Order, TranscriptLine
from aria.prompt import CHECK_IN, CONNECTING, SILENT_GOODBYE
from aria.seed import reset_orders
from aria.settings import VoiceSettings, save_settings
from aria.tools import CallState


class ScriptedLLM(llm.LLM):
    """Plays the next step each time: a sentence to say, or (tool name, arguments)."""

    def __init__(self, *steps):
        super().__init__()
        self.steps = list(steps)

    def chat(self, *, chat_ctx, tools=None, conn_options, **_):
        return _Stream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


class _Stream(llm.LLMStream):
    async def _run(self):
        step = self._llm.steps.pop(0)
        if isinstance(step, str):
            delta = llm.ChoiceDelta(role="assistant", content=step)
        else:
            name, arguments = step
            delta = llm.ChoiceDelta(role="assistant", tool_calls=[llm.FunctionToolCall(
                name=name, arguments=json.dumps(arguments), call_id=f"c{len(self._llm.steps)}")])
        self._event_ch.send_nowait(llm.ChatChunk(id="x", delta=delta))


@pytest.fixture
def factory():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        reset_orders(db)
        db.add(Call())
        db.commit()
    return factory


def hold_call(factory, steps, customer_says, wait=0.0, silence=None, ended=None):
    async def call():
        state = CallState(call_pk=1)
        async with AgentSession(llm=ScriptedLLM(*steps), user_away_timeout=silence) as session:
            agent.watch_call(session, state, factory)
            aria = agent.Aria(state, factory)
            await session.start(aria)
            for line in customer_says:
                await aria.on_user_turn_completed(None, None)  # a real call does this by itself
                await session.run(user_input=line)
            closed = asyncio.Event()
            session.on("close", lambda event: closed.set())
            await asyncio.sleep(wait)
            if ended is not None:
                ended.append(closed.is_set())
    asyncio.run(call())
    with factory() as db:
        return [(t.speaker, t.text) for t in db.scalars(select(TranscriptLine).order_by(TranscriptLine.id))]


LOOK_UP = ("get_order_details", {"order_id": "ORD-103", "phone_last4": "1177"})


def cancel(confirmed):
    return ("cancel_order", {"order_id": "ORD-103", "confirmed": confirmed})


def test_cancel_call_from_start_to_finish(factory):
    lines = hold_call(
        factory,
        [LOOK_UP, cancel(False), "Shall I cancel it?", cancel(True), "It is cancelled."],
        ["Cancel ORD-103, digits 1177", "Yes please"])
    assert lines == [
        ("customer", "Cancel ORD-103, digits 1177"), ("aria", "Shall I cancel it?"),
        ("customer", "Yes please"), ("aria", "It is cancelled."),
    ]
    with factory() as db:
        assert db.get(Order, "ORD-103").status == "Cancelled"


def test_model_skipping_the_question_cancels_nothing(factory):
    hold_call(factory, [LOOK_UP, cancel(True), "Shall I cancel it?"], ["Cancel ORD-103, 1177"])
    with factory() as db:
        assert db.get(Order, "ORD-103").status == "Processing"


def test_handoff_during_a_call(factory):
    handoff = {"reason": "CUSTOMER_REQUEST", "summary": "Wants a person."}
    ended = []
    lines = hold_call(factory, [("transfer_to_human", handoff)],
                      ["I want a human"], wait=0.5, ended=ended)
    assert lines[-1] == ("aria", CONNECTING["en"])
    assert ended == [True]  # nobody is left waiting on the line
    with factory() as db:
        assert db.scalars(select(Handoff)).one().summary == "Wants a person."


def test_fixed_sentences_follow_the_chosen_language(factory, monkeypatch):
    monkeypatch.setattr(agent, "SILENCE_SECONDS", 0.2)
    with factory() as db:
        save_settings(db, VoiceSettings(language="Hindi"))
    lines = hold_call(factory, [], [], wait=1.5, silence=0.2)
    assert lines[0] == ("aria", CHECK_IN["hi"])


def test_silence_gets_one_check_in_then_a_goodbye(factory, monkeypatch):
    monkeypatch.setattr(agent, "SILENCE_SECONDS", 0.3)
    lines = hold_call(factory, [], [], wait=2.5, silence=0.3)
    assert lines == [("aria", CHECK_IN["en"]), ("aria", SILENT_GOODBYE["en"])]
