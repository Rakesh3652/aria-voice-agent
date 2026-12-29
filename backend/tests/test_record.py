import asyncio
import json
from datetime import timedelta

import pytest

from aria.db import make_session_factory
from aria.models import Call, TranscriptLine, now
from aria.record import Opinion, ask_opinion, build_record, conversation_text, save_record
from aria.seed import reset_orders
from aria.settings import VoiceSettings, save_settings
from aria.tools import CallState, cancel_order, get_order_details, transfer_to_human

GOOD = {"customer_intent": "CANCEL_ORDER", "left_open": "", "customer_sentiment": "NEUTRAL",
        "call_summary": "Customer asked to cancel ORD-103. It was cancelled."}


class FakeModel:
    """Gives the next answer each time. An Exception is raised instead of returned."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def chat(self, *, chat_ctx):
        return self

    async def collect(self):
        self.text = self.answers.pop(0)
        if isinstance(self.text, Exception):
            raise self.text
        return self


@pytest.fixture
def factory(engine):
    factory = make_session_factory(engine)
    with factory() as db:
        reset_orders(db)
        db.add(Call())
        db.commit()
    return factory


def customer_says(db, text, **more):
    db.add(TranscriptLine(call_pk=1, speaker="customer", text=text, **more))
    db.commit()


def test_record_of_a_cancelled_order_matches_the_brief(factory):
    with factory() as db:
        save_settings(db, VoiceSettings(speed=1.1, tone="Empathetic"))
        customer_says(db, "मेरा order cancel कर दो")
        state = CallState(call_pk=1)
        get_order_details(db, state, "ORD-103", "1177")
        cancel_order(db, state, "ORD-103", confirmed=False)
        state.user_turn += 1
        cancel_order(db, state, "ORD-103", confirmed=True)
    asyncio.run(save_record(factory, 1, FakeModel(json.dumps(GOOD))))
    with factory() as db:
        assert db.get(Call, 1).record == {
            "call_id": "CALL-0001", "customer_intent": "CANCEL_ORDER", "order_id": "ORD-103",
            "customer_verified": True, "resolution_status": "RESOLVED",
            "tools_used": ["get_order_details", "cancel_order"], "handed_off_to_human": False,
            "language": "Hinglish", "customer_sentiment": "NEUTRAL",
            "voice_settings": {"speed": 1.1, "tone": "Empathetic", "reply_length": "Short"},
            "call_summary": GOOD["call_summary"]}


def test_handoff_is_escalated_even_if_the_model_says_resolved(factory):
    with factory() as db:
        customer_says(db, "Connect me to a person")
        transfer_to_human(db, CallState(call_pk=1), "CUSTOMER_REQUEST", "Wants a person.")
        record = build_record(db, db.get(Call, 1), Opinion(**GOOD))
    assert record["resolution_status"] == "ESCALATED"
    assert record["handed_off_to_human"] is True


def test_order_that_was_never_verified_is_left_out(factory):
    with factory() as db:
        get_order_details(db, CallState(call_pk=1), "ORD-103", "9999")
        record = build_record(db, db.get(Call, 1), None)
    assert (record["order_id"], record["customer_verified"]) == (None, False)
    assert record["tools_used"] == ["get_order_details"]


def test_caller_who_was_never_verified_is_not_resolved(factory):
    with factory() as db:
        customer_says(db, "Where is order 103? 9999")
        get_order_details(db, CallState(call_pk=1), "ORD-103", "9999")
        assert build_record(db, db.get(Call, 1), Opinion(**GOOD))["resolution_status"] == "UNRESOLVED"


@pytest.mark.parametrize("problem, answers", [
    ("speaking", [json.dumps(GOOD)]),
    ("thinking", []),  # the model is what broke, so it is not asked
])
def test_a_call_cut_off_by_a_broken_service_is_not_resolved(factory, problem, answers):
    with factory() as db:
        customer_says(db, "Is delivery free?")
    asyncio.run(save_record(factory, 1, FakeModel(*answers), problem))
    with factory() as db:
        record = db.get(Call, 1).record
    assert record["resolution_status"] == "UNRESOLVED"
    assert record["call_summary"].startswith("The call ended early because")


def test_silent_call_is_described_without_the_model(factory):
    asyncio.run(save_record(factory, 1, FakeModel()))  # this model has no answer to give
    with factory() as db:
        record = db.get(Call, 1).record
    assert record["resolution_status"] == "UNRESOLVED"
    assert record["call_summary"] == "The customer did not say anything."


def test_record_is_saved_when_the_model_is_down(factory):
    with factory() as db:
        customer_says(db, "Is delivery free?")
    asyncio.run(save_record(factory, 1, FakeModel(ConnectionError("down"))))
    with factory() as db:
        record = db.get(Call, 1).record
    assert record["customer_intent"] == record["resolution_status"] == "UNKNOWN"
    assert "read the transcript" in record["call_summary"]


@pytest.mark.parametrize("answers, understood", [
    (["Here you go:\n```json\n" + json.dumps(GOOD) + "\n```"], True),
    (["I cannot do that", json.dumps(GOOD)], True),  # asked again once
    (["no", json.dumps(GOOD | {"customer_intent": "FREE_REFUND"})], False),
])
def test_only_a_valid_description_is_accepted(answers, understood):
    assert (asyncio.run(ask_opinion(FakeModel(*answers), "call")) is not None) == understood


def test_tool_results_sit_between_the_right_lines(factory):
    with factory() as db:
        customer_says(db, "Order 103, 1177")
        get_order_details(db, CallState(call_pk=1), "ORD-103", "1177")
        customer_says(db, "Thanks", at=now() + timedelta(seconds=5))
        assert conversation_text(db, 1).splitlines() == [
            "CUSTOMER: Order 103, 1177", "TOOL get_order_details ORD-103: FOUND", "CUSTOMER: Thanks"]


def test_unanswered_question_is_not_resolved(factory):
    with factory() as db:
        customer_says(db, "Do you ship to Dubai?")
        opinion = Opinion(**GOOD | {"left_open": "Shipping to Dubai"})
        assert build_record(db, db.get(Call, 1), opinion)["resolution_status"] == "UNRESOLVED"
