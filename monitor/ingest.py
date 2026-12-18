"""Recibe las lecturas, las valida, las guarda y mantiene las alarmas.

Cada lectura se procesa en una sola transacción: o queda guardada con su efecto
sobre las alarmas, o no queda nada.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from .domain.detector import Baseline, Event, Level, Settings, VariableDetector
from .domain.machines import MACHINES, VARIABLES
from .models import AlarmRow, BaselineRow, MachineRow, MinuteRow, ReadingRow

log = logging.getLogger(__name__)

MAX_CLOCK_SKEW = timedelta(minutes=5)
PURGE_EVERY = 10_000
MINUTE_RETENTION = timedelta(days=90)
RECOMPUTE = timedelta(minutes=10)  # margen para lecturas que llegan tarde

_AGGREGATES = [(f"{v}_{s}", f"{s}({v})") for v in VARIABLES for s in ("avg", "min", "max")]
ROLLUP = text(f"""
    insert into reading_minute (machine_id, minute, n, {", ".join(c for c, _ in _AGGREGATES)})
    select machine_id, date_trunc('minute', ts), count(*), {", ".join(e for _, e in _AGGREGATES)}
    from reading where ts >= :since and ts < :until
    group by 1, 2
    on conflict (machine_id, minute) do update set
        n = excluded.n, {", ".join(f"{c} = excluded.{c}" for c, _ in _AGGREGATES)}
""")

Measure = Annotated[float, Field(ge=0, le=10_000, allow_inf_nan=False)]


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ts: AwareDatetime
    temperature: Measure
    vibration: Measure
    current: Measure


@dataclass
class Counters:
    stored: int = 0
    duplicated: int = 0
    rejected: int = 0
    failed: int = 0


class Ingest:
    def __init__(self, sessions: sessionmaker[Session], settings: Settings | None = None,
                 retention_days: int = 7):
        self.sessions = sessions
        self.settings = settings or Settings()
        self.retention = timedelta(days=retention_days)
        self.counters = Counters()
        self.detectors: dict[str, dict[str, VariableDetector]] = {}

    def sync_machines(self) -> None:
        with self.sessions.begin() as db:
            for m in MACHINES.values():
                row = {"name": m.name, "kind": m.kind}
                db.execute(insert(MachineRow).values(id=m.id, **row)
                           .on_conflict_do_update(index_elements=["id"], set_=row))
        self.purge()

    def handle(self, machine_id: str, payload: bytes) -> None:
        """Punto de entrada de cada mensaje. Nunca lanza: un mensaje malo no puede frenar al resto."""
        if machine_id not in MACHINES:
            return self._reject(machine_id, "máquina desconocida")
        try:
            reading = Reading.model_validate_json(payload)
        except ValidationError as error:
            return self._reject(machine_id, f"{error.error_count()} errores de validación")
        if reading.ts > datetime.now(UTC) + MAX_CLOCK_SKEW:
            return self._reject(machine_id, "fecha futura")
        try:
            self._store(machine_id, reading)
        except Exception:
            # Lo que el detector tiene en memoria puede no coincidir con la base: se vuelve a leer de ahí.
            self.detectors.pop(machine_id, None)
            self.counters.failed += 1
            log.exception("No se pudo guardar una lectura de %s", machine_id)

    def _reject(self, machine_id: str, reason: str) -> None:
        self.counters.rejected += 1
        log.warning("Lectura de %r rechazada: %s", machine_id, reason)

    def _store(self, machine_id: str, reading: Reading) -> None:
        with self.sessions.begin() as db:
            detectors = self.detectors.get(machine_id) or self._load(db, machine_id)
            inserted = db.execute(
                insert(ReadingRow).values(machine_id=machine_id, **reading.model_dump())
                .on_conflict_do_nothing().returning(ReadingRow.ts)
            ).first()
            if inserted is None:
                self.counters.duplicated += 1
                return
            for variable, detector in detectors.items():
                self._evaluate(db, machine_id, variable, detector, getattr(reading, variable), reading.ts)
        self.counters.stored += 1
        if self.counters.stored % PURGE_EVERY == 0:
            self.purge()

    def _evaluate(self, db: Session, machine_id: str, variable: str, detector: VariableDetector,
                  value: float, ts: datetime) -> None:
        was_learning = detector.baseline is None
        event = detector.update(value)
        if was_learning and detector.baseline:
            db.add(BaselineRow(machine_id=machine_id, variable=variable,
                               mean=detector.baseline.mean, std=detector.baseline.std))
        if event is None:
            return
        critical_at = ts if detector.level == Level.CRITICAL else None
        if event == Event.OPENED:
            db.add(AlarmRow(machine_id=machine_id, variable=variable, level=detector.level, value=value,
                            opened_at=ts, critical_at=critical_at))
            return
        changes = {"closed_at": ts} if event == Event.CLOSED else {
            "level": Level.CRITICAL, "critical_at": critical_at, "value": value}
        db.execute(update(AlarmRow).where(AlarmRow.machine_id == machine_id, AlarmRow.variable == variable,
                                          AlarmRow.closed_at.is_(None)).values(**changes))

    def _load(self, db: Session, machine_id: str) -> dict[str, VariableDetector]:
        """Arma los detectores de una máquina con lo que ya hay en la base."""
        baselines = {b.variable: Baseline(b.mean, b.std) for b in db.scalars(
            select(BaselineRow).where(BaselineRow.machine_id == machine_id))}
        levels = {a.variable: Level(a.level) for a in db.scalars(
            select(AlarmRow).where(AlarmRow.machine_id == machine_id, AlarmRow.closed_at.is_(None)))}
        recent = list(db.scalars(
            select(ReadingRow).where(ReadingRow.machine_id == machine_id)
            .order_by(ReadingRow.ts.desc()).limit(self.settings.learning - 1)))[::-1]
        detectors = {}
        for v in VARIABLES:
            detector = VariableDetector(MACHINES[machine_id].specs[v].limit, self.settings,
                                        baselines.get(v), levels.get(v))
            detector.warm_up([getattr(r, v) for r in recent])
            detectors[v] = detector
        self.detectors[machine_id] = detectors
        return detectors

    def rollup(self, now: datetime | None = None) -> None:
        """Resume por minuto las lecturas de los minutos ya cerrados. Se puede repetir sin duplicar."""
        until = (now or datetime.now(UTC)).replace(second=0, microsecond=0)
        with self.sessions.begin() as db:
            last = db.scalar(text("select max(minute) from reading_minute"))
            first = db.scalar(select(func.min(ReadingRow.ts)))
            if first is None:
                return
            since = max(first, last - RECOMPUTE) if last else first
            db.execute(ROLLUP, {"since": since, "until": until})

    def purge(self) -> None:
        now = datetime.now(UTC)
        with self.sessions.begin() as db:
            db.execute(delete(ReadingRow).where(ReadingRow.ts < now - self.retention))
            db.execute(delete(MinuteRow).where(MinuteRow.minute < now - MINUTE_RETENTION))
