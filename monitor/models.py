from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    String,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .domain.machines import VARIABLES

Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class MachineRow(Base):
    __tablename__ = "machine"

    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20))


class ReadingRow(Base):
    """La clave (máquina, momento) hace que un mensaje MQTT repetido no se guarde dos veces."""

    __tablename__ = "reading"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machine.id"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(Timestamp, primary_key=True)
    temperature: Mapped[float]
    vibration: Mapped[float]
    current: Mapped[float]


class BaselineRow(Base):
    """Lo que el detector aprendió como normal; sobrevive a los reinicios."""

    __tablename__ = "baseline"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machine.id"), primary_key=True)
    variable: Mapped[str] = mapped_column(String(20), primary_key=True)
    mean: Mapped[float]
    std: Mapped[float]


class AlarmRow(Base):
    __tablename__ = "alarm"
    __table_args__ = (
        CheckConstraint("level in ('warning', 'critical')", name="alarm_level"),
        CheckConstraint("outcome in ('real', 'false')", name="alarm_outcome"),
        CheckConstraint("cause is null or outcome = 'real'", name="alarm_cause_only_if_real"),
        # Como mucho una alarma abierta por máquina y variable.
        Index("alarm_open_unique", "machine_id", "variable", unique=True,
              postgresql_where=text("closed_at is null")),
        Index("alarm_opened_at", "opened_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machine.id"))
    variable: Mapped[str] = mapped_column(String(20))
    level: Mapped[str] = mapped_column(String(10))
    value: Mapped[float]
    opened_at: Mapped[datetime] = mapped_column(Timestamp)
    critical_at: Mapped[datetime | None] = mapped_column(Timestamp)
    closed_at: Mapped[datetime | None] = mapped_column(Timestamp)
    acknowledged_at: Mapped[datetime | None] = mapped_column(Timestamp)
    outcome: Mapped[str | None] = mapped_column(String(10))
    cause: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(500))
    diagnosed_at: Mapped[datetime | None] = mapped_column(Timestamp)


class MinuteRow(Base):
    """Promedio, mínimo y máximo por minuto. Se guarda más tiempo que las lecturas crudas."""

    __tablename__ = "reading_minute"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machine.id"), primary_key=True)
    minute: Mapped[datetime] = mapped_column(Timestamp, primary_key=True)
    n: Mapped[int]


for _v in VARIABLES:
    for _s in ("avg", "min", "max"):
        setattr(MinuteRow, f"{_v}_{_s}", Column(f"{_v}_{_s}", Float, nullable=False))
