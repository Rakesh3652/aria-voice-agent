"""Each test is a rule from the brief."""

import pytest
from sqlalchemy import select

from aria.models import Call, Handoff, Order, ToolEvent
from aria.seed import reset_orders
from aria.tools import cancel_order, get_order_details, transfer_to_human

PHONES = {"ORD-101": "4321", "ORD-102": "8890", "ORD-103": "1177",
          "ORD-104": "5602", "ORD-105": "7345", "ORD-106": "2468"}


def verify(db, state, order_id):
    result = get_order_details(db, state, order_id, PHONES[order_id])
    assert result["code"] == "FOUND"
    return result["order"]


def cancel_with_yes(db, state, order_id):
    first = cancel_order(db, state, order_id, confirmed=False)
    state.user_turn += 1  # the customer says yes
    return first, cancel_order(db, state, order_id, confirmed=True)


# Looking up an order

@pytest.mark.parametrize("order_id", PHONES)
def test_every_sample_order_can_be_found(db, state, order_id):
    assert verify(db, state, order_id)["order_id"] == order_id


def test_spoken_details_work(db, state):
    assert get_order_details(db, state, "ek sau teen", "double one double seven")["ok"]


@pytest.mark.parametrize("order_id, digits", [("ORD-103", "9999"), ("ORD-999", "1177")])
def test_wrong_details_share_nothing(db, state, order_id, digits):
    result = get_order_details(db, state, order_id, digits)
    assert result["code"] == "NO_MATCH"
    assert "order" not in result
    assert "Ananya" not in str(result)
    assert state.verified == {}


def test_wrong_phone_and_unknown_order_look_the_same(db, new_call):
    wrong_phone = get_order_details(db, new_call(), "ORD-103", "9999")
    unknown = get_order_details(db, new_call(), "ORD-999", "9999")
    assert wrong_phone == unknown


@pytest.mark.parametrize("order_id, digits, code", [
    ("", "1177", "NEED_ORDER_ID"), (None, "1177", "NEED_ORDER_ID"),
    ("my last order", "1177", "NEED_ORDER_ID"),
    ("ORD-103", "", "NEED_PHONE_DIGITS"), ("ORD-103", None, "NEED_PHONE_DIGITS"),
    ("ORD-103", "77", "NEED_PHONE_DIGITS"),
])
def test_missing_or_unclear_input_asks_again(db, state, order_id, digits, code):
    assert get_order_details(db, state, order_id, digits)["code"] == code
    assert state.failed_checks == 0  # mishearing is not a wrong guess


def test_guessing_is_stopped_after_three_wrong_tries(db, state):
    for guess in ("0000", "1111", "2222"):
        assert get_order_details(db, state, "ORD-103", guess)["code"] == "NO_MATCH"
    assert get_order_details(db, state, "ORD-103", "1177")["code"] == "TOO_MANY_ATTEMPTS"


@pytest.mark.parametrize("order_id, can_return, can_report_damage", [
    ("ORD-102", False, False),  # delivered 14 days ago
    ("ORD-104", True, False),   # delivered 3 days ago
    ("ORD-106", True, True),    # delivered yesterday
    ("ORD-105", False, False),  # not delivered yet
])
def test_policy_windows(db, state, order_id, can_return, can_report_damage):
    order = verify(db, state, order_id)
    assert order["within_return_window"] is can_return
    assert order["within_damage_window"] is can_report_damage
    assert order["return_decision"].startswith("YES only if" if can_return else "NO")


@pytest.mark.parametrize("order_id, too_late", [("ORD-102", True), ("ORD-104", True), ("ORD-106", False)])
def test_late_damage_reports_are_all_answered_the_same_way(db, state, order_id, too_late):
    assert verify(db, state, order_id)["damage_decision"].startswith("NO replacement") is too_late


# Cancelling an order

def test_cancel_happy_path(db, state, new_call):
    verify(db, state, "ORD-103")
    first, second = cancel_with_yes(db, state, "ORD-103")
    assert first["code"] == "CONFIRM_FIRST"
    assert "Green Tea Face Wash + Toner" in first["message"]
    assert second["code"] == "CANCELLED"
    # The next caller sees the change too.
    assert verify(db, new_call(), "ORD-103")["status"] == "Cancelled"


@pytest.mark.parametrize("order_id", ["ORD-101", "ORD-102", "ORD-104", "ORD-105", "ORD-106"])
def test_only_processing_orders_can_be_cancelled(db, state, order_id):
    before = verify(db, state, order_id)["status"]
    first, second = cancel_with_yes(db, state, order_id)
    assert first["code"] == second["code"] == "TOO_LATE"
    assert db.get(Order, order_id).status == before


def test_cancel_needs_verification(db, state):
    _, result = cancel_with_yes(db, state, "ORD-103")
    assert result["code"] == "NOT_VERIFIED"
    assert db.get(Order, "ORD-103").status == "Processing"


def test_verifying_one_order_does_not_unlock_another(db, state):
    verify(db, state, "ORD-101")
    assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "NOT_VERIFIED"


def test_model_cannot_confirm_for_the_customer(db, state):
    verify(db, state, "ORD-103")
    for _ in range(3):  # confirmed=true, but the customer has not spoken since
        assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "CONFIRM_FIRST"
    assert db.get(Order, "ORD-103").status == "Processing"


def test_customer_says_no(db, state):
    verify(db, state, "ORD-103")
    cancel_order(db, state, "ORD-103", confirmed=False)
    state.user_turn += 2  # "no", and later they bring it up again
    # Asking again starts over: the earlier question no longer counts.
    assert cancel_order(db, state, "ORD-103", confirmed=False)["code"] == "CONFIRM_FIRST"
    assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "CONFIRM_FIRST"
    assert db.get(Order, "ORD-103").status == "Processing"


def test_order_shipped_while_we_were_talking(db, state):
    verify(db, state, "ORD-103")
    cancel_order(db, state, "ORD-103", confirmed=False)
    state.user_turn += 1
    db.get(Order, "ORD-103").status = "Shipped"
    db.commit()
    assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "TOO_LATE"


def test_a_customer_who_just_said_yes_is_not_asked_again(db, state):
    verify(db, state, "ORD-103")
    cancel_order(db, state, "ORD-103", confirmed=False)
    state.user_turn += 1  # "yes", but the model forgets that it had asked
    assert cancel_order(db, state, "ORD-103", confirmed=False)["code"] == "ALREADY_ASKED"
    assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "CANCELLED"


def test_an_old_question_is_asked_again(db, state):
    verify(db, state, "ORD-103")
    cancel_order(db, state, "ORD-103", confirmed=False)
    state.user_turn += 3
    assert cancel_order(db, state, "ORD-103", confirmed=False)["code"] == "CONFIRM_FIRST"
    assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "CONFIRM_FIRST"


def test_cancelling_twice(db, state):
    verify(db, state, "ORD-103")
    cancel_with_yes(db, state, "ORD-103")
    assert cancel_order(db, state, "ORD-103", confirmed=True)["code"] == "ALREADY_CANCELLED"


# Passing the call to a person

def test_handoff_saves_the_whole_story(db, state):
    verify(db, state, "ORD-106")
    result = transfer_to_human(db, state, "DAMAGED_ITEM", "Bottle arrived broken.", "ORD-106")
    saved = db.scalars(select(Handoff)).one()
    assert result["ok"]
    assert (saved.customer_name, saved.order_id, saved.reason, saved.summary) == (
        "Imran Khan", "ORD-106", "DAMAGED_ITEM", "Bottle arrived broken.")


def test_unverified_caller_still_gets_a_person_but_no_name(db, state):
    result = transfer_to_human(db, state, "CUSTOMER_REQUEST", "Wants a person.", "ORD-103")
    assert result["ok"]
    assert result["handoff"]["customer_name"] is None
    assert result["handoff"]["customer_verified"] is False


def test_handoff_never_fails_on_an_odd_reason(db, state):
    assert transfer_to_human(db, state, "whatever", "Needs help.")["ok"]


# Records and reset

def test_every_attempt_is_recorded(db, state):
    get_order_details(db, state, "ORD-103", "9999")
    verify(db, state, "ORD-103")
    cancel_with_yes(db, state, "ORD-103")
    events = [(e.tool, e.code) for e in db.scalars(select(ToolEvent).order_by(ToolEvent.id))]
    assert events == [
        ("get_order_details", "NO_MATCH"), ("get_order_details", "FOUND"),
        ("cancel_order", "CONFIRM_FIRST"), ("cancel_order", "CANCELLED"),
    ]


def test_reset_restores_orders_and_keeps_history(db, state):
    verify(db, state, "ORD-103")
    cancel_with_yes(db, state, "ORD-103")
    reset_orders(db)
    assert db.get(Order, "ORD-103").status == "Processing"
    assert db.scalars(select(Call)).all()
    assert db.scalars(select(ToolEvent)).all()


def test_call_id_format(db, state):
    assert db.get(Call, state.call_pk).call_id == "CALL-0001"
