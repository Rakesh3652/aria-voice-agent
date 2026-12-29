"""The three actions Aria can take during a call.

The language model decides WHEN to call a tool. These functions decide WHETHER it
is allowed. So a clever caller, or a bad instruction in the control panel, cannot
make Aria leak an order or cancel one that has already shipped.

Every function returns a dict: `ok`, a short `code`, and `message`, which tells the
model what to do next. Nothing here raises an error for bad input from the caller.
"""

from dataclasses import dataclass, field

from sqlalchemy import update
from sqlalchemy.orm import Session

from aria.models import Handoff, Order, OrderStatus, ToolEvent
from aria.spoken import parse_last4, parse_order_id

RETURN_WINDOW_HOURS = 7 * 24
DAMAGE_WINDOW_HOURS = 48
MAX_FAILED_CHECKS = 3  # four digits are easy to guess, so stop after three wrong tries

HANDOFF_REASONS = {"DAMAGED_ITEM", "CUSTOMER_REQUEST", "NOT_COVERED", "VERIFICATION_FAILED"}


@dataclass
class CallState:
    """What this call knows so far. A new call starts empty, so callers never mix."""

    call_pk: int
    user_turn: int = 0  # goes up by one each time the customer finishes speaking
    verified: dict[str, str] = field(default_factory=dict)  # order id -> customer name
    failed_checks: int = 0
    pending_cancel: tuple[str, int] | None = None  # (order id, turn when Aria asked)
    problem: str | None = None  # the service that broke and ended the call: see PROBLEMS in record.py


def get_order_details(db: Session, state: CallState, order_id: str, phone_last4: str) -> dict:
    """Share an order only when the order ID and the phone digits belong together."""
    tool = "get_order_details"
    if state.failed_checks >= MAX_FAILED_CHECKS:
        return _result(db, state, tool, False, "TOO_MANY_ATTEMPTS",
                       "Do not try again. Apologise and offer to connect them to a person.")

    parsed_id = parse_order_id(order_id)
    if parsed_id is None:
        return _result(db, state, tool, False, "NEED_ORDER_ID",
                       "The order ID was missing or unclear. Ask for it again. Do not guess.")
    digits = parse_last4(phone_last4)
    if digits is None:
        return _result(db, state, tool, False, "NEED_PHONE_DIGITS",
                       "Ask for the last 4 digits of the phone number on the order.",
                       order_id=parsed_id)

    order = db.get(Order, parsed_id, populate_existing=True)
    if order is None or order.phone_last4 != digits:
        state.failed_checks += 1
        # Same answer for both cases, so nobody can find out which order IDs exist.
        return _result(db, state, tool, False, "NO_MATCH",
                       "These details do not match an order. Say so without saying which part "
                       "is wrong, and ask for both again.", order_id=parsed_id)

    state.failed_checks = 0
    state.verified[order.id] = order.customer_name
    return _result(db, state, tool, True, "FOUND", "Verified. Answer only what was asked.",
                   order_id=order.id, order=describe_order(order))


def cancel_order(db: Session, state: CallState, order_id: str, confirmed: bool) -> dict:
    """Cancel an order that is still in Processing, after the customer says yes."""
    tool = "cancel_order"
    parsed_id = parse_order_id(order_id)
    if parsed_id is None:
        return _result(db, state, tool, False, "NEED_ORDER_ID",
                       "The order ID was missing or unclear. Ask for it again. Do not guess.")
    if parsed_id not in state.verified:
        return _result(db, state, tool, False, "NOT_VERIFIED",
                       "Verify the caller with get_order_details first.", order_id=parsed_id)

    order = db.get(Order, parsed_id, populate_existing=True)
    if order is None or order.status != OrderStatus.PROCESSING:
        return _refuse_cancel(db, state, parsed_id, order)

    # The yes must come in a later turn than the question. This stops the model from
    # asking and answering its own question in one go.
    asked = state.pending_cancel
    if not confirmed and asked and asked[0] == parsed_id and state.user_turn == asked[1] + 1:
        # Without this, a customer who had just said yes was asked a second time.
        return _result(db, state, tool, False, "ALREADY_ASKED",
                       "You asked this just now. If the customer clearly said yes, call this again "
                       "at once with confirmed=true. If not, do not cancel.", order_id=parsed_id)
    if not (confirmed and asked and asked[0] == parsed_id and state.user_turn > asked[1]):
        if not confirmed or asked is None or asked[0] != parsed_id:
            state.pending_cancel = (parsed_id, state.user_turn)
        return _result(db, state, tool, False, "CONFIRM_FIRST",
                       f"Repeat the order ({parsed_id}, {order.item}), ask if they want to cancel "
                       "it, and wait for a clear yes. Then call this again with confirmed=true.",
                       order_id=parsed_id)

    # The status is checked again inside the update itself. If the warehouse ships the
    # order at this exact moment, no row matches and nothing is cancelled.
    changed = db.execute(
        update(Order)
        .where(Order.id == parsed_id, Order.status == OrderStatus.PROCESSING)
        .values(status=OrderStatus.CANCELLED, note="Cancelled at the customer's request.")
    ).rowcount
    state.pending_cancel = None
    db.refresh(order)
    if not changed:
        return _refuse_cancel(db, state, parsed_id, order)
    return _result(db, state, tool, True, "CANCELLED", "Tell the customer it is cancelled.",
                   order_id=order.id, order=describe_order(order))


def transfer_to_human(
    db: Session, state: CallState, reason: str, summary: str, order_id: str | None = None
) -> dict:
    """Save everything a person needs, so the customer does not repeat the story."""
    parsed_id = parse_order_id(order_id) if order_id else None
    if parsed_id is None and len(state.verified) == 1:
        parsed_id = next(iter(state.verified))
    name = state.verified.get(parsed_id) if parsed_id else None
    # A customer must never be refused a person because the model chose an odd reason.
    clean_reason = reason if reason in HANDOFF_REASONS else "CUSTOMER_REQUEST"
    db.add(Handoff(
        call_pk=state.call_pk, order_id=parsed_id, customer_name=name,
        customer_verified=name is not None, reason=clean_reason, summary=summary.strip(),
    ))
    return _result(db, state, "transfer_to_human", True, "HANDED_OFF",
                   "The customer is told they are being connected.", order_id=parsed_id,
                   handoff={"order_id": parsed_id, "customer_name": name,
                            "customer_verified": name is not None,
                            "reason": clean_reason, "summary": summary.strip()})


def describe_order(order: Order) -> dict:
    """The order plus the policy sums, so the model never has to count days itself."""
    age = order.delivered_hours_ago if order.status == OrderStatus.DELIVERED else None
    return {
        "order_id": order.id,
        "customer_name": order.customer_name,
        "item": order.item,
        "value_inr": order.value_inr,
        "payment": order.payment,
        "status": str(order.status),
        "has_shipped": order.status not in (OrderStatus.PROCESSING, OrderStatus.CANCELLED),
        "courier": order.courier,
        "tracking_id": order.tracking_id,
        "note": order.note,
        "return_decision": _return_decision(age),
        "damage_decision": _damage_decision(age),
        "can_cancel": order.status == OrderStatus.PROCESSING,
        "within_return_window": age is not None and age <= RETURN_WINDOW_HOURS,
        "within_damage_window": age is not None and age <= DAMAGE_WINDOW_HOURS,
    }


def _return_decision(age: int | None) -> str:
    """Decided here, in words, so the model repeats a decision instead of making one."""
    if age is None:
        return "NO. It has not been delivered, so there is nothing to return yet."
    if age > RETURN_WINDOW_HOURS:
        return (f"NO. It was delivered {age // 24} days ago, and returns are accepted only within 7 days "
                "of delivery. You cannot make an exception.")
    return ("YES only if the item is unopened, unused and in its original packaging. "
            "If it was opened or used: NO. You cannot make an exception.")


def _damage_decision(age: int | None) -> str:
    if age is not None and age > DAMAGE_WINDOW_HOURS:
        return ("NO replacement. Damage must be reported within 48 hours of delivery. Say this kindly, "
                "then ask if they still want to speak to a person. Promise nothing.")
    return "Only if they say it arrived damaged or defective: call transfer_to_human with reason DAMAGED_ITEM."


def _refuse_cancel(
    db: Session, state: CallState, order_id: str, order: Order | None
) -> dict:
    state.pending_cancel = None
    status = order.status if order else None
    if status == OrderStatus.CANCELLED:
        code, message = "ALREADY_CANCELLED", "Say this order is already cancelled."
    elif status in (OrderStatus.SHIPPED, OrderStatus.OUT_FOR_DELIVERY):
        code = "TOO_LATE"
        message = "Say it has left the warehouse and cannot be cancelled, but they may refuse it at the door."
    elif status == OrderStatus.DELIVERED:
        code, message = "TOO_LATE", "Say a delivered order cannot be cancelled. Explain the return policy."
    else:
        code, message = "NO_MATCH", "This order was not found. Ask for the order ID again."
    return _result(db, state, "cancel_order", False, code, message, order_id=order_id,
                   status=str(status) if status else None)


def _result(
    db: Session, state: CallState, tool: str, ok: bool, code: str, message: str,
    order_id: str | None = None, **extra
) -> dict:
    """Record the attempt, save, and build the answer for the model."""
    db.add(ToolEvent(call_pk=state.call_pk, tool=tool, order_id=order_id, code=code))
    db.commit()
    return {"ok": ok, "code": code, "message": message, **extra}
