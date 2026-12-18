"""Diagnóstico de alarmas y resumen de lecturas por minuto"""

import sqlalchemy as sa
from alembic import op

from monitor.domain.machines import VARIABLES

revision = "0002"
down_revision = "0001"

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("alarm", sa.Column("outcome", sa.String(10)))
    op.add_column("alarm", sa.Column("cause", sa.String(20)))
    op.add_column("alarm", sa.Column("note", sa.String(500)))
    op.add_column("alarm", sa.Column("diagnosed_at", TS))
    op.create_check_constraint("alarm_outcome", "alarm", "outcome in ('real', 'false')")
    op.create_check_constraint("alarm_cause_only_if_real", "alarm", "cause is null or outcome = 'real'")
    op.create_table(
        "reading_minute",
        sa.Column("machine_id", sa.String(20), sa.ForeignKey("machine.id"), primary_key=True),
        sa.Column("minute", TS, primary_key=True),
        sa.Column("n", sa.Integer, nullable=False),
        *[sa.Column(f"{v}_{s}", sa.Float, nullable=False) for v in VARIABLES for s in ("avg", "min", "max")],
    )


def downgrade() -> None:
    op.drop_table("reading_minute")
    op.drop_constraint("alarm_cause_only_if_real", "alarm")
    op.drop_constraint("alarm_outcome", "alarm")
    for column in ("diagnosed_at", "note", "cause", "outcome"):
        op.drop_column("alarm", column)
