"""The six sample orders. Run `python -m aria.seed` to load or reset them."""

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from aria.db import make_engine, make_session_factory
from aria.models import Base, Order, OrderStatus

DAY = 24


def sample_orders() -> list[Order]:
    return [
        Order(id="ORD-101", customer_name="Priya Sharma", phone_last4="4321",
              item="Vitamin C Serum (30ml)", value_inr=699, payment="Prepaid",
              status=OrderStatus.OUT_FOR_DELIVERY, courier="BlueDart", tracking_id="BD-982103",
              note="Expected by 6 PM today."),
        Order(id="ORD-102", customer_name="Rahul Verma", phone_last4="8890",
              item="Hydrating Sunscreen SPF 50", value_inr=499, payment="Prepaid",
              status=OrderStatus.DELIVERED, courier="Delhivery", tracking_id="DL-441029",
              note="Delivered 14 days ago.", delivered_hours_ago=14 * DAY),
        Order(id="ORD-103", customer_name="Ananya Patel", phone_last4="1177",
              item="Green Tea Face Wash + Toner", value_inr=850, payment="COD",
              status=OrderStatus.PROCESSING, note="Ordered 3 hours ago."),
        Order(id="ORD-104", customer_name="Karan Mehta", phone_last4="5602",
              item="Night Repair Cream", value_inr=1250, payment="Prepaid",
              status=OrderStatus.DELIVERED, courier="BlueDart", tracking_id="BD-982377",
              note="Delivered 3 days ago.", delivered_hours_ago=3 * DAY),
        Order(id="ORD-105", customer_name="Sneha Iyer", phone_last4="7345",
              item="Skincare Gift Box", value_inr=2799, payment="Prepaid",
              status=OrderStatus.SHIPPED, courier="Delhivery", tracking_id="DL-441506",
              note="Expected in 2 days."),
        Order(id="ORD-106", customer_name="Imran Khan", phone_last4="2468",
              item="Rose Toner (glass bottle)", value_inr=450, payment="COD",
              status=OrderStatus.DELIVERED, courier="BlueDart", tracking_id="BD-982410",
              note="Delivered yesterday.", delivered_hours_ago=1 * DAY),
    ]


def reset_orders(db: Session) -> None:
    """Put the original orders back. Call history is kept."""
    db.execute(delete(Order))
    db.add_all(sample_orders())
    db.commit()


def prepare(engine: Engine) -> None:
    """Create the tables, and add the sample orders if there are none yet."""
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as db:
        if db.scalar(select(Order).limit(1)) is None:
            reset_orders(db)


if __name__ == "__main__":
    engine = make_engine()
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as session:
        reset_orders(session)
    print(f"Loaded {len(sample_orders())} sample orders into {engine.url.get_backend_name()}.")
