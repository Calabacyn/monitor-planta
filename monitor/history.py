"""Consultas del historial: indicadores por máquina, series resumidas y exportaciones."""

import csv
import io
from collections.abc import Iterator
from datetime import datetime

from sqlalchemy import Float, and_, cast, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from .domain.machines import LABELS, MACHINES, VARIABLES
from .domain.reliability import AlarmFacts, combine, failures, summarize
from .models import AlarmRow, MinuteRow, ReadingRow

NICE_BUCKETS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400)


def _seconds(ts: datetime | None) -> float | None:
    return ts.timestamp() if ts else None


def _ms(seconds: float | None) -> int | None:
    return round(seconds * 1000) if seconds is not None else None


def _overlapping(since: datetime, until: datetime):
    return and_(AlarmRow.opened_at < until, or_(AlarmRow.closed_at.is_(None), AlarmRow.closed_at >= since))


def _facts(alarms) -> list[AlarmFacts]:
    return [AlarmFacts(_seconds(a.opened_at), _seconds(a.critical_at), _seconds(a.closed_at), a.outcome)
            for a in alarms]




def summary(db: Session, since: datetime, until: datetime) -> dict:
    observed = dict(db.execute(
        select(MinuteRow.machine_id, func.count())
        .where(MinuteRow.minute >= since, MinuteRow.minute < until).group_by(MinuteRow.machine_id)
    ).all())
    alarms = list(db.scalars(select(AlarmRow).where(_overlapping(since, until))))
    start, end = since.timestamp(), until.timestamp()
    machines = []
    for m in MACHINES.values():
        facts = _facts(a for a in alarms if a.machine_id == m.id)
        machines.append({"id": m.id, "name": m.name,
                         **summarize(facts, observed.get(m.id, 0) * 60, start, end)})
    plant = combine(machines)
    return {"since": _ms(start), "until": _ms(end), "plant": plant, "machines": machines}


def series(db: Session, machine_id: str, since: datetime, until: datetime, points: int) -> dict:
    span = (until - since).total_seconds()
    bucket = next((b for b in NICE_BUCKETS if span / b <= points), NICE_BUCKETS[-1])
    slot = func.date_bin(func.make_interval(0, 0, 0, 0, 0, 0, bucket), MinuteRow.minute, since)
    columns = [slot.label("slot")]
    for v in VARIABLES:
        avg, low, high = (getattr(MinuteRow, f"{v}_{s}") for s in ("avg", "min", "max"))
        columns += [(func.sum(avg * MinuteRow.n) / cast(func.sum(MinuteRow.n), Float)).label(f"{v}_avg"),
                    func.min(low).label(f"{v}_min"), func.max(high).label(f"{v}_max")]
    rows = db.execute(select(*columns).where(MinuteRow.machine_id == machine_id, MinuteRow.minute >= since,
                                             MinuteRow.minute < until).group_by(slot).order_by(slot)).all()
    alarms = db.scalars(select(AlarmRow).where(AlarmRow.machine_id == machine_id, _overlapping(since, until)))
    m = MACHINES[machine_id]
    return {
        "bucket": bucket,
        "times": [_ms(r.slot.timestamp()) for r in rows],
        "failures": [[_ms(f.start), _ms(f.end)] for f in failures(_facts(alarms))],
        "variables": [{
            "key": v, "label": LABELS[v][0], "unit": LABELS[v][1], "limit": m.specs[v].limit,
            **{s: [round(getattr(r, f"{v}_{s}"), 3) for r in rows] for s in ("avg", "min", "max")},
        } for v in VARIABLES],
    }


def _csv(rows: Iterator[list]) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for i, row in enumerate(rows):
        writer.writerow(row)
        if i % 1000 == 999:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()


def _iso(ts: datetime | None) -> str:
    return ts.isoformat() if ts else ""


def alarms_csv(sessions: sessionmaker[Session], query) -> Iterator[str]:
    """Abre su propia sesión: el archivo se genera mientras se descarga."""
    def rows():
        yield ["id", "maquina", "variable", "nivel", "valor", "inicio", "critica", "cierre",
               "vista", "diagnostico", "causa", "nota"]
        with sessions() as db:
            for a in db.scalars(query.execution_options(yield_per=500)):
                yield [a.id, a.machine_id, a.variable, a.level, a.value, _iso(a.opened_at), _iso(a.critical_at),
                       _iso(a.closed_at), _iso(a.acknowledged_at), a.outcome or "", a.cause or "", a.note or ""]
    return _csv(rows())


def readings_csv(sessions: sessionmaker[Session], machine_id: str, since: datetime, until: datetime) -> Iterator[str]:
    def rows():
        yield ["momento", *VARIABLES]
        query = (select(ReadingRow).where(ReadingRow.machine_id == machine_id, ReadingRow.ts >= since,
                                          ReadingRow.ts < until).order_by(ReadingRow.ts))
        with sessions() as db:
            for r in db.scalars(query.execution_options(yield_per=2000)):
                yield [r.ts.isoformat(), *(getattr(r, v) for v in VARIABLES)]
    return _csv(rows())
