"""A whole call by text, with a scripted stand-in for the language model."""

import asyncio
import json
import time

import pytest
from livekit.agents import AgentSession, APIStatusError, llm
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from aria import agent
from aria.db import make_session_factory
from aria.models import Call, Handoff, Order, TranscriptLine
from aria.prompt import CHECK_IN, CONNECTING, SILENT_GOODBYE, SORRY, TIME_UP
from aria.seed import reset_orders
from aria.settings import VoiceSettings, save_settings
from aria.tools import CallState


SILENT = object()  # the service takes the question and never answers


class ScriptedLLM(llm.LLM):
    """Plays the next step each time: a sentence to say, (tool name, arguments), an error, or SILENT."""

    def __init__(self, *steps):
        super().__init__()
        self.steps = list(steps)

    def chat(self, *, chat_ctx, tools=None, conn_options, **_):
        return _Stream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


class _Stream(llm.LLMStream):
    async def _run(self):
        step = self._llm.steps.pop(0)
        if step is SILENT:
            await asyncio.sleep(60)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, str):
            delta = llm.ChoiceDelta(role="assistant", content=step)
        else:
            name, arguments = step
            delta = llm.ChoiceDelta(role="assistant", tool_calls=[llm.FunctionToolCall(
                name=name, arguments=json.dumps(arguments), call_id=f"c{len(self._llm.steps)}")])
        self._event_ch.send_nowait(llm.ChatChunk(id="x", delta=delta))


@pytest.fixture
def factory(engine):
    factory = make_session_factory(engine)
    with factory() as db:
        reset_orders(db)
        db.add(Call())
        db.commit()
    return factory


def hold_call(factory, steps, customer_says, until_ended=False, silence=None):
    async def call():
        state = CallState(call_pk=1)
        async with AgentSession(llm=ScriptedLLM(*steps), user_away_timeout=silence) as session:
            ended = asyncio.Event()
            session.on("close", lambda event: ended.set())
            agent.watch_call(session, state, factory)
            aria = agent.Aria(state, factory)
            await session.start(aria)
            for line in customer_says:
                await aria.on_user_turn_completed(None, None)  # a real call does this by itself
                await session.run(user_input=line)
            if until_ended:  # fails the test if Aria never hangs up
                await asyncio.wait_for(ended.wait(), timeout=20)
    asyncio.run(call())
    with factory() as db:
        lines = db.scalars(select(TranscriptLine).order_by(TranscriptLine.id)).all()
    return [(line.speaker, line.text) for line in lines]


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
    lines = hold_call(factory, [("transfer_to_human", handoff)],
                      ["I want a human"], until_ended=True)  # nobody is left waiting on the line
    assert lines[-1] == ("aria", CONNECTING["en"])
    with factory() as db:
        assert db.scalars(select(Handoff)).one().summary == "Wants a person."


def test_fixed_sentences_follow_the_chosen_language(factory, monkeypatch):
    monkeypatch.setattr(agent, "SILENCE_SECONDS", 0.2)
    with factory() as db:
        save_settings(db, VoiceSettings(language="Hindi"))
    lines = hold_call(factory, [], [], until_ended=True, silence=0.2)
    assert lines[0] == ("aria", CHECK_IN["hi"])


def test_silence_gets_one_check_in_then_a_goodbye(factory, monkeypatch):
    monkeypatch.setattr(agent, "SILENCE_SECONDS", 0.3)
    lines = hold_call(factory, [], [], until_ended=True, silence=0.3)
    assert lines == [("aria", CHECK_IN["en"]), ("aria", SILENT_GOODBYE["en"])]


def test_a_very_long_call_is_ended_politely(factory, monkeypatch):
    monkeypatch.setattr(agent, "MAX_CALL_SECONDS", 0.3)
    assert hold_call(factory, [], [], until_ended=True) == [("aria", TIME_UP["en"])]


def test_response_time_includes_the_pause_the_customer_waits_through():
    assert agent.response_time({"e2e_latency": 0.63}) == 1030
    assert agent.response_time({}) is None  # the greeting answers nobody


def broken_call(factory, steps, break_it=lambda: None):
    """Holds a call in which a service fails. Returns what Aria said, the problem shown, and the seconds it took."""
    async def call():
        state, shown = CallState(call_pk=1), []

        async def show(part):
            shown.append(part)

        async with AgentSession(llm=ScriptedLLM(*steps), user_away_timeout=None) as session:
            ended = asyncio.Event()
            session.on("close", lambda event: ended.set())
            aria = agent.Aria(state, factory)
            aria.report_problem = agent.watch_call(session, state, factory, show_problem=show)
            await session.start(aria)
            break_it()
            started = time.monotonic()
            session.generate_reply(user_input="Where is order 103? 1177")
            await asyncio.wait_for(ended.wait(), timeout=20)
            said = [m.text_content for m in session.history.messages() if m.role == "assistant"]
            assert state.problem == shown[0]
            return said, shown, time.monotonic() - started
    return asyncio.run(call())


def test_broken_model_gives_one_message_and_an_apology_then_ends(factory):
    refused = APIStatusError("no credit", status_code=403, retryable=False)
    said, shown, _ = broken_call(factory, [refused] * 5)
    assert (said, shown) == ([SORRY["en"]], ["thinking"])


def test_model_that_never_answers_does_not_keep_the_customer_waiting(factory, monkeypatch):
    monkeypatch.setattr(agent, "ANSWER_SECONDS", 0.5)
    said, shown, seconds = broken_call(factory, [SILENT] * 5)
    assert (said, shown) == ([SORRY["en"]], ["thinking"])
    assert seconds < 5


def test_database_failing_in_a_call_ends_it_with_an_apology(factory):
    broken = []

    def maybe_broken():
        if broken:
            raise OperationalError("select 1", {}, Exception("away"))
        return factory()

    said, shown, _ = broken_call(maybe_broken, [LOOK_UP, "I am not needed"], lambda: broken.append(True))
    assert (said, shown) == ([SORRY["en"]], ["orders"])


@pytest.mark.parametrize("line, order", [
    ("ORD-103 is still in Processing. Would you like me to cancel it?", "ORD-103"),
    ("क्या मैं ORD-103 cancel कर दूँ?", "ORD-103"),
    ("I can't cancel ORD-101, it has shipped. Anything else I can help with?", None),
    ("Would you like to cancel ORD-101 or ORD-103?", None),  # a yes would not say which one
    ("Would you like me to cancel it?", None),  # she did not say which order
])
def test_a_yes_counts_only_after_aria_named_one_order_and_asked(line, order):
    history = llm.ChatContext.empty()
    history.add_message(role="assistant", content=line)
    assert agent.asked_to_cancel(history) == order


def test_a_yes_counts_when_aria_asked_in_her_own_words(factory):
    hold_call(factory,
              [LOOK_UP, "ORD-103 is in Processing. Shall I cancel it?", cancel(True), "It is cancelled."],
              ["Can I cancel ORD-103? Digits 1177", "Yes please"])
    with factory() as db:
        assert db.get(Order, "ORD-103").status == "Cancelled"
