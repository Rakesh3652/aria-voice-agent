"""Database tables."""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    # Without the time zone, PostgreSQL would save the hour of whatever zone its server uses.
    type_annotation_map = {datetime: DateTime(timezone=True)}


class OrderStatus(StrEnum):
    PROCESSING = "Processing"
    SHIPPED = "Shipped"
    OUT_FOR_DELIVERY = "Out for Delivery"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)  # e.g. ORD-103
    customer_name: Mapped[str] = mapped_column(String(100))
    phone_last4: Mapped[str] = mapped_column(String(4))
    item: Mapped[str] = mapped_column(String(200))
    value_inr: Mapped[int]
    payment: Mapped[str] = mapped_column(String(20))  # Prepaid or COD
    status: Mapped[str] = mapped_column(String(30))
    courier: Mapped[str | None] = mapped_column(String(50))
    tracking_id: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str] = mapped_column(String(200))
    # An age, not a date, so "delivered 3 days ago" is still true next week.
    # A real shop would store the delivery date here.
    delivered_hours_ago: Mapped[int | None]


class Call(Base):
    __tablename__ = "calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(default=now)
    ended_at: Mapped[datetime | None]
    record: Mapped[dict | None] = mapped_column(JSON)  # the structured summary, saved at the end

    @property
    def call_id(self) -> str:
        return f"CALL-{self.id:04d}"


class TranscriptLine(Base):
    __tablename__ = "transcript_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_pk: Mapped[int] = mapped_column(ForeignKey("calls.id"), index=True)
    speaker: Mapped[str] = mapped_column(String(10))  # customer or aria
    text: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(default=now)
    response_ms: Mapped[int | None]  # how long Aria took to start speaking


class ToolEvent(Base):
    """One row each time Aria uses a tool, including the times it refuses."""

    __tablename__ = "tool_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_pk: Mapped[int] = mapped_column(ForeignKey("calls.id"), index=True)
    tool: Mapped[str] = mapped_column(String(50))
    order_id: Mapped[str | None] = mapped_column(String(16))  # as asked for, so not always real
    code: Mapped[str] = mapped_column(String(50))
    at: Mapped[datetime] = mapped_column(default=now)


class Handoff(Base):
    """What the human sees when Aria passes a call on."""

    __tablename__ = "handoffs"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_pk: Mapped[int] = mapped_column(ForeignKey("calls.id"), index=True)
    order_id: Mapped[str | None] = mapped_column(String(16))
    customer_name: Mapped[str | None] = mapped_column(String(100))
    customer_verified: Mapped[bool]
    reason: Mapped[str] = mapped_column(String(50))
    summary: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(default=now)


class QualityScore(Base):
    """Kept apart from the call record, so the record has exactly the fields the shop asked for."""

    __tablename__ = "quality_scores"

    call_pk: Mapped[int] = mapped_column(ForeignKey("calls.id"), primary_key=True)
    result: Mapped[dict] = mapped_column(JSON)


class Setting(Base):
    """Voice settings chosen in the control panel."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
