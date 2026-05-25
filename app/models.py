"""SQLAlchemy models."""
from datetime import datetime
from sqlalchemy import String, Integer, DateTime, Boolean, Float, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Order(Base):
    """One Mintsoft order, enriched with DPD tracking once delivered."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_number: Mapped[str | None] = mapped_column(String(100), index=True)
    external_reference: Mapped[str | None] = mapped_column(String(255))

    client_id: Mapped[int | None] = mapped_column(Integer, index=True)
    client_name: Mapped[str | None] = mapped_column(String(255), index=True)

    created_date: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    dispatched_date: Mapped[datetime | None] = mapped_column(DateTime, index=True)

    courier_name: Mapped[str | None] = mapped_column(String(100), index=True)
    courier_service: Mapped[str | None] = mapped_column(String(200))
    tracking_number: Mapped[str | None] = mapped_column(String(100), index=True)

    status: Mapped[str | None] = mapped_column(String(100))

    ship_country: Mapped[str | None] = mapped_column(String(10))
    ship_postcode: Mapped[str | None] = mapped_column(String(20))

    delivered_date: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    last_tracking_event: Mapped[str | None] = mapped_column(String(255))
    last_tracking_check: Mapped[datetime | None] = mapped_column(DateTime)
    tracking_status: Mapped[str | None] = mapped_column(String(50), index=True)

    warehouse_sla_met: Mapped[bool | None] = mapped_column(Boolean, index=True)
    delivery_sla_met: Mapped[bool | None] = mapped_column(Boolean, index=True)
    transit_hours: Mapped[float | None] = mapped_column(Float)

    first_seen: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_updated: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


Index("ix_orders_client_courier_dispatched", Order.client_name, Order.courier_name, Order.dispatched_date)


class SyncState(Base):
    __tablename__ = "sync_state"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str | None] = mapped_column(String(500))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
