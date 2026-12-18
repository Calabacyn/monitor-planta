import logging
import threading
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from . import history, queries, topics
from .config import config
from .domain.machines import MACHINES
from .ingest import Ingest
from .models import AlarmRow
from .mqtt import connect

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)
PANEL = Path(__file__).parent.parent / "panel"


MAX_RANGE = timedelta(days=31)
ROLLUP_EVERY = 30  # segundos


class Diagnosis(BaseModel):
    outcome: Literal["real", "false"]
    cause: Literal["bearing", "cooling", "jam", "other"] | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def cause_only_if_real(self):
        if self.cause and self.outcome != "real":
            raise ValueError("La causa solo se indica si fue una falla real")
        return self


class Range:
    """Período pedido. Por defecto, las últimas 24 horas."""

    def __init__(self, since: AwareDatetime | None = None, until: AwareDatetime | None = None):
        self.until = until or datetime.now(UTC)
        self.since = since or self.until - timedelta(days=1)
        if self.since >= self.until:
            raise HTTPException(422, "El inicio tiene que ser anterior al fin")
        if self.until - self.since > MAX_RANGE:
            raise HTTPException(422, "El período no puede superar los 31 días")


class FaultRequest(BaseModel):
    machineId: str
    kind: Literal["bearing", "cooling", "jam"]


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as db:
        yield db


Db = Annotated[Session, Depends(get_db)]
Period = Annotated[Range, Depends()]


def known(machine_id: str) -> str:
    if machine_id not in MACHINES:
        raise HTTPException(404, "No existe esa máquina")
    return machine_id


def rollup_loop(ingest: Ingest, stop: threading.Event) -> None:
    while not stop.wait(ROLLUP_EVERY):
        try:
            ingest.rollup()
        except Exception:
            log.exception("No se pudo resumir por minuto")


def create_app(database_url: str = config.database_url, with_mqtt: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_engine(database_url, pool_pre_ping=True)
        app.state.sessions = sessionmaker(engine, expire_on_commit=False)
        app.state.ingest = Ingest(app.state.sessions, retention_days=config.retention_days)
        app.state.ingest.sync_machines()
        app.state.mqtt = None
        stop = threading.Event()
        if with_mqtt:
            app.state.mqtt = connect("monitor-api", topics.READINGS, app.state.ingest.handle)
            threading.Thread(target=rollup_loop, args=(app.state.ingest, stop), daemon=True).start()
        yield
        stop.set()
        if app.state.mqtt:
            app.state.mqtt.disconnect()
            app.state.mqtt.loop_stop()
        engine.dispose()

    app = FastAPI(title="Monitor de planta", version="0.1.0", lifespan=lifespan)

    @app.get("/api/health")
    def health(request: Request, db: Db):
        try:
            db.execute(text("select 1"))
        except SQLAlchemyError:
            log.exception("La base no responde")
            raise HTTPException(503, "La base de datos no responde") from None
        mqtt = request.app.state.mqtt
        return {"database": True, "mqtt": bool(mqtt and mqtt.is_connected()),
                "readings": vars(request.app.state.ingest.counters)}

    @app.get("/api/panel")
    def panel(request: Request, db: Db):
        return {"now": queries.ms(datetime.now(UTC)), "controls": config.simulator_controls,
                **queries.snapshot(db, request.app.state.ingest)}

    @app.get("/api/machines/{machine_id}/readings")
    def readings(machine_id: str, db: Db, since: AwareDatetime | None = None,
                 until: AwareDatetime | None = None, limit: Annotated[int, Query(ge=1, le=5000)] = 500):
        if machine_id not in MACHINES:
            raise HTTPException(404, "No existe esa máquina")
        return [{"ts": r.ts, "temperature": r.temperature, "vibration": r.vibration, "current": r.current}
                for r in queries.list_readings(db, machine_id, since, until, limit)]

    def alarm_query(period: Range | None, machine: str | None, level: str | None, diagnosis: str | None,
                    only_open: bool = False):
        query = select(AlarmRow)
        if period:
            query = query.where(AlarmRow.opened_at >= period.since, AlarmRow.opened_at < period.until)
        if machine:
            query = query.where(AlarmRow.machine_id == known(machine))
        if level:
            query = query.where(AlarmRow.level == level)
        if only_open:
            query = query.where(AlarmRow.closed_at.is_(None))
        if diagnosis == "pending":
            query = query.where(AlarmRow.outcome.is_(None), AlarmRow.closed_at.is_not(None))
        elif diagnosis:
            query = query.where(AlarmRow.outcome == diagnosis)
        return query

    Level = Annotated[Literal["warning", "critical"] | None, Query()]
    DiagnosisFilter = Annotated[Literal["pending", "real", "false"] | None, Query()]

    @app.get("/api/alarms")
    def alarms(db: Db, response: Response, since: AwareDatetime | None = None, until: AwareDatetime | None = None,
               machine: str | None = None, level: Level = None, diagnosis: DiagnosisFilter = None,
               only_open: bool = False, limit: Annotated[int, Query(ge=1, le=500)] = 50,
               offset: Annotated[int, Query(ge=0)] = 0):
        period = Range(since, until) if since or until else None
        query = alarm_query(period, machine, level, diagnosis, only_open)
        response.headers["X-Total-Count"] = str(db.scalar(select(func.count()).select_from(query.subquery())))
        rows = db.scalars(query.order_by(AlarmRow.opened_at.desc(), AlarmRow.id.desc()).limit(limit).offset(offset))
        return [queries.alarm_dict(a) for a in rows]

    @app.get("/api/alarms.csv")
    def alarms_csv(request: Request, period: Period, machine: str | None = None):
        query = alarm_query(period, machine, None, None).order_by(AlarmRow.opened_at)
        return StreamingResponse(history.alarms_csv(request.app.state.sessions, query), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="alarmas.csv"'})

    @app.put("/api/alarms/{alarm_id}/diagnosis")
    def diagnose(alarm_id: int, body: Diagnosis, db: Db):
        alarm = db.get(AlarmRow, alarm_id)
        if alarm is None:
            raise HTTPException(404, "No existe esa alarma")
        alarm.outcome, alarm.cause = body.outcome, body.cause
        alarm.note = body.note.strip() if body.note and body.note.strip() else None
        alarm.diagnosed_at = datetime.now(UTC)
        db.commit()
        return queries.alarm_dict(alarm)

    @app.get("/api/history")
    def history_summary(db: Db, period: Period):
        return history.summary(db, period.since, period.until)

    @app.get("/api/machines/{machine_id}/series")
    def machine_series(machine_id: str, db: Db, period: Period,
                       points: Annotated[int, Query(ge=10, le=1000)] = 240):
        return history.series(db, known(machine_id), period.since, period.until, points)

    @app.get("/api/machines/{machine_id}/readings.csv")
    def readings_csv(machine_id: str, request: Request, period: Period):
        rows = history.readings_csv(request.app.state.sessions, known(machine_id), period.since, period.until)
        return StreamingResponse(rows, media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="lecturas-{machine_id}.csv"'})

    @app.post("/api/alarms/{alarm_id}/ack")
    def acknowledge(alarm_id: int, db: Db):
        alarm = db.get(AlarmRow, alarm_id)
        if alarm is None:
            raise HTTPException(404, "No existe esa alarma")
        if alarm.acknowledged_at is None:
            alarm.acknowledged_at = datetime.now(UTC)
            db.commit()
        return queries.alarm_dict(alarm)

    @app.post("/api/simulator/faults", status_code=202)
    def start_fault(body: FaultRequest, request: Request):
        if not config.simulator_controls:
            raise HTTPException(403, "Los controles del simulador están desactivados")
        if body.machineId not in MACHINES:
            raise HTTPException(404, "No existe esa máquina")
        mqtt = request.app.state.mqtt
        if not mqtt or not mqtt.is_connected():
            raise HTTPException(503, "Sin conexión con la planta")
        mqtt.publish(topics.command(body.machineId), body.kind, qos=1)
        return {"accepted": True}

    @app.middleware("http")
    async def revalidate(request: Request, call_next):
        # El panel cambia con cada versión: el navegador tiene que preguntar antes de usar su copia.
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    if PANEL.exists():
        app.mount("/", StaticFiles(directory=PANEL, html=True), name="panel")
    return app


app = create_app()
