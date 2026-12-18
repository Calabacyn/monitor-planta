"""Máquinas, lecturas, línea de base y alarmas"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "machine",
        sa.Column("id", sa.String(20), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
    )
    op.create_table(
        "reading",
        sa.Column("machine_id", sa.String(20), sa.ForeignKey("machine.id"), primary_key=True),
        sa.Column("ts", TS, primary_key=True),
        sa.Column("temperature", sa.Float, nullable=False),
        sa.Column("vibration", sa.Float, nullable=False),
        sa.Column("current", sa.Float, nullable=False),
    )
    op.create_table(
        "baseline",
        sa.Column("machine_id", sa.String(20), sa.ForeignKey("machine.id"), primary_key=True),
        sa.Column("variable", sa.String(20), primary_key=True),
        sa.Column("mean", sa.Float, nullable=False),
        sa.Column("std", sa.Float, nullable=False),
    )
    op.create_table(
        "alarm",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("machine_id", sa.String(20), sa.ForeignKey("machine.id"), nullable=False),
        sa.Column("variable", sa.String(20), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("opened_at", TS, nullable=False),
        sa.Column("critical_at", TS),
        sa.Column("closed_at", TS),
        sa.Column("acknowledged_at", TS),
        sa.CheckConstraint("level in ('warning', 'critical')", name="alarm_level"),
    )
    op.create_index("alarm_open_unique", "alarm", ["machine_id", "variable"], unique=True,
                    postgresql_where=sa.text("closed_at is null"))
    op.create_index("alarm_opened_at", "alarm", ["opened_at"])


def downgrade() -> None:
    for table in ("alarm", "baseline", "reading", "machine"):
        op.drop_table(table)
