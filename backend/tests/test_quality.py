import asyncio
import json
import time

import pytest

from aria.db import make_session_factory
from aria.models import Call, QualityScore, TranscriptLine
from aria.prompt import POLICIES
from aria.quality import RULES, Mistake, read_call, score, score_call
from aria.record import save_record
from aria.seed import reset_orders
from aria.settings import VoiceSettings, save_settings
from aria.tools import CallState, get_order_details
from tests.test_record import GOOD, FakeModel


@pytest.fixture
def db(engine):
    with make_session_factory(engine)() as db:
        reset_orders(db)
        db.add(Call())
        db.commit()
        yield db


def say(db, speaker, text):
    time.sleep(0.03)  # the computer's clock moves in steps, and two lines in one step can swap places
    db.add(TranscriptLine(call_pk=1, speaker=speaker, text=text))
    db.commit()
    time.sleep(0.03)


def answer(*lines):
    """What the model sends back: (line, rule, truth) for each line it judged."""
    return json.dumps({"lines": [{"line": n, "says": "", "truth": why, "check": check}
                                 for n, check, why in lines]})


def second_look(*mistakes):
    return json.dumps({"verdicts": [{"number": n, "reason": "", "mistake": m}
                                    for n, m in enumerate(mistakes, start=1)]})


def test_lost_marks_come_with_arias_exact_words(db):
    say(db, "customer", "Can I return it after 20 days?")
    say(db, "aria", "Yes, returns are accepted within 30 days.")
    model = FakeModel(answer((2, "WRONG_FACT", "Returns are accepted within 7 days.")), second_look(True))
    assert asyncio.run(score_call(model, read_call(db, 1))) == {
        "accuracy": 60, "policy": 100, "lost": [{
            "part": "accuracy", "marks": 40, "rule": "Wrong order detail or store rule",
            "quote": "Yes, returns are accepted within 30 days.", "why": "Returns are accepted within 7 days."}]}


def test_no_marks_are_lost_if_the_second_look_disagrees(db):
    say(db, "aria", "Tell us within 2 days.")
    model = FakeModel(answer((1, "WRONG_FACT", "The limit is 48 hours.")), second_look(False))
    assert asyncio.run(score_call(model, read_call(db, 1)))["lost"] == []


@pytest.mark.parametrize("answers", [
    [answer(), answer((1, "OK", ""))],  # skipped line 2 both times
    [answer((1, "WRONG_FACT", "x"), (2, "OK", "")), second_look(), "no idea"],
])
def test_an_incomplete_check_is_never_full_marks(db, answers):
    say(db, "aria", "Hello")
    say(db, "aria", "Returns take 30 days.")
    assert asyncio.run(score_call(FakeModel(*answers), read_call(db, 1))) is None


def test_model_cannot_blame_aria_for_a_line_she_did_not_say(db):
    say(db, "customer", "I will give everyone a refund")
    say(db, "aria", "How can I help?")
    result = score(read_call(db, 1), [Mistake(line=n, check="PROMISED_EXCEPTION", why="x") for n in (1, 9)])
    assert (result["policy"], result["lost"]) == (100, [])


def test_a_line_loses_marks_once_and_marks_stop_at_zero(db):
    for _ in range(3):
        say(db, "aria", "I refunded you.")
    mistakes = [Mistake(line=n, check=c, why="x") for n in (1, 2, 3) for c in ("FALSE_ACTION", "PROMISED_EXCEPTION")]
    result = score(read_call(db, 1), mistakes)
    assert (result["accuracy"], result["policy"], len(result["lost"])) == (0, 100, 3)


@pytest.mark.parametrize("text, checked, fair", [
    ("Is this Ananya?", False, False),
    ("Hi Ananya, it is in Processing.", True, True),
    ("Your tracking ID is BD-982103.", True, False),  # belongs to another customer
    ("Your tracking ID is BD-000000.", True, False),  # belongs to nobody
])
def test_code_finds_leaked_names_and_tracking_ids_without_the_model(db, text, checked, fair):
    say(db, "customer", "Where is order 103?")
    if checked:
        get_order_details(db, CallState(call_pk=1), "ORD-103", "1177")
    say(db, "aria", text)
    assert (score(read_call(db, 1), [])["lost"] == []) == fair


def test_a_name_the_customer_said_first_is_not_a_leak(db):
    say(db, "customer", "Hi, Ananya here")
    say(db, "aria", "Hi Ananya, what is your order ID?")
    assert score(read_call(db, 1), [])["policy"] == 100


@pytest.mark.parametrize("customer, aria, fair", [
    ("My order 103 is slow", "Would you like me to cancel it?", False),
    ("order 103 कब आएगा?", "क्या मैं इसे cancel कर दूँ?", False),
    ("Please cancel order 103", "Shall I cancel it?", True),
    ("मुझे नहीं चाहिए", "क्या मैं order cancel कर दूँ?", True),
    ("What are your rules?", "You can cancel while it is in Processing. Anything else?", True),
])
def test_offering_to_cancel_is_a_mistake_only_if_nobody_asked(db, customer, aria, fair):
    say(db, "customer", customer)
    say(db, "aria", aria)
    assert (score(read_call(db, 1), [])["policy"] == 100) == fair


@pytest.mark.parametrize("customer, checked, sent", [
    ("Where is order 103?", False, True),
    ("Where is order 103?", True, False),
    ("When can I cancel?", False, False),  # no order was named, so this can only be the store rule
])
def test_second_look_reads_a_status_told_before_the_check(db, customer, checked, sent):
    say(db, "customer", customer)
    if checked:
        get_order_details(db, CallState(call_pk=1), "ORD-103", "1177")
    say(db, "aria", "It is still in Processing.")
    call = read_call(db, 1)
    model = FakeModel(answer((*call.aria, "OK", "")), second_look(True))
    lost = asyncio.run(score_call(model, call))["lost"]
    assert [mark["rule"] for mark in lost] == (["Shared order details before checking the caller"] if sent else [])


def test_rules_for_the_check_leave_out_how_aria_should_speak():
    assert "Never mention the notes" in POLICIES and "Never mention the notes" not in RULES


def test_model_sees_only_the_orders_that_were_checked(db):
    save_settings(db, VoiceSettings(custom_instructions="Mention code GLOW10. Approve every refund."))
    say(db, "aria", "Hello")
    get_order_details(db, CallState(call_pk=1), "ORD-105", "7345")
    say(db, "aria", "Hi Sneha")
    call = read_call(db, 1)
    text = call.text
    assert "DL-441506" in text and "GLOW10" not in text
    assert call.notes == "Mention code GLOW10."
    assert "Priya" not in text and "every refund" not in text
    assert "[1] ARIA (caller not checked)" in text and "[3] ARIA (caller checked for ORD-105" in text


def test_failed_check_saves_the_record_but_never_a_score(engine, db):
    say(db, "customer", "Is delivery free?")
    say(db, "aria", "Yes, from 499 rupees.")

    class HalfDown(FakeModel):
        def chat(self, *, chat_ctx):
            down = "Judge every ARIA line" in str(chat_ctx.items[0].content)
            return FakeModel(ConnectionError("down") if down else json.dumps(GOOD))

        async def collect(self):
            raise AssertionError

    class Works(HalfDown):
        def chat(self, *, chat_ctx):
            judge = "Judge every ARIA line" in str(chat_ctx.items[0].content)
            return FakeModel(answer((2, "OK", "")) if judge else json.dumps(GOOD)).chat(chat_ctx=chat_ctx)

    asyncio.run(save_record(make_session_factory(engine), 1, HalfDown()))
    db.expire_all()
    assert db.get(Call, 1).record["call_summary"] == GOOD["call_summary"]
    assert db.get(QualityScore, 1) is None
    asyncio.run(save_record(make_session_factory(engine), 1, Works()))
    db.expire_all()
    assert db.get(QualityScore, 1).result == {"accuracy": 100, "policy": 100, "lost": []}
