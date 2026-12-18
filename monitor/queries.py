"""Lecturas de la base para la API."""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .domain.machines import LABELS, MACHINES, VARIABLES
from .ingest import Ingest
from .models import AlarmRow, BaselineRow, ReadingRow

WINDOW = timedelta(minutes=5)


def ms(ts: datetime | None) -> int | None:
    return round(ts.timestamp() * 1000) if ts else None


def alarm_dict(a: AlarmRow) -> dict:
    return {
        "id": a.id, "machineId": a.machine_id, "variable": a.variable, "level": a.level, "value": a.value,
        "openedAt": ms(a.opened_at), "criticalAt": ms(a.critical_at), "closedAt": ms(a.closed_at),
        "acknowledgedAt": ms(a.acknowledged_at), "outcome": a.outcome, "cause": a.cause, "note": a.note,
        "diagnosedAt": ms(a.diagnosed_at),
    }


def list_alarms(db: Session, only_open: bool = False, limit: int = 20) -> list[dict]:
    query = select(AlarmRow).order_by(AlarmRow.closed_at.is_not(None), AlarmRow.opened_at.desc()).limit(limit)
    if only_open:
        query = query.where(AlarmRow.closed_at.is_(None))
    return [alarm_dict(a) for a in db.scalars(query)]


def list_readings(db: Session, machine_id: str, since: datetime | None, until: datetime | None,
                  limit: int) -> list[ReadingRow]:
    """Las lecturas más recientes del período pedido, en orden cronológico."""
    query = select(ReadingRow).where(ReadingRow.machine_id == machine_id)
    if since:
        query = query.where(ReadingRow.ts >= since)
    if until:
        query = query.where(ReadingRow.ts <= until)
    return list(db.scalars(query.order_by(ReadingRow.ts.desc()).limit(limit)))[::-1]


def snapshot(db: Session, ingest: Ingest) -> dict:
    """Todo lo que el panel necesita para dibujarse, en un solo pedido."""
    baselines = {(b.machine_id, b.variable): b for b in db.scalars(select(BaselineRow))}
    machines = []
    for m in MACHINES.values():
        last = db.scalar(select(func.max(ReadingRow.ts)).where(ReadingRow.machine_id == m.id))
        rows = list_readings(db, m.id, last - WINDOW, None, 600) if last else []
        detectors = ingest.detectors.get(m.id, {})
        variables = []
        for v in VARIABLES:
            b = baselines.get((m.id, v))
            variables.append({
                "key": v, "label": LABELS[v][0], "unit": LABELS[v][1], "limit": m.specs[v].limit,
                "mean": b.mean if b else None, "std": b.std if b else None,
                "learned": detectors[v].learned if v in detectors else 0,
                "values": [getattr(r, v) for r in rows],
            })
        machines.append({"id": m.id, "name": m.name, "kind": m.kind, "lastReading": ms(last),
                         "times": [ms(r.ts) for r in rows], "variables": variables})
    return {"learning": ingest.settings.learning, "threshold": ingest.settings.threshold,
            "machines": machines, "alarms": list_alarms(db)}
