import json
from datetime import UTC, datetime, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from monitor.ingest import Ingest
from monitor.models import Base

START = (datetime.now(UTC) - timedelta(hours=1)).replace(second=0, microsecond=0)
HEALTHY = {"temperature": 62.0, "vibration": 2.1, "current": 18.0}


class Plant:
    """Manda lecturas a la aplicación como si llegaran por MQTT, una por segundo."""

    def __init__(self, ingest: Ingest, tick: int = 0):
        self.ingest = ingest
        self.tick = tick

    def send(self, count: int = 1, machine: str = "MOT-01", **values) -> None:
        for _ in range(count):
            self.tick += 1
            wobble = 0.05 * (-1) ** self.tick
            reading = {k: v + wobble for k, v in {**HEALTHY, **values}.items()}
            reading["ts"] = (START + timedelta(seconds=self.tick)).isoformat()
            self.ingest.handle(machine, json.dumps(reading).encode())


@pytest.fixture
def plant(client):
    return Plant(client.app.state.ingest)


def test_models_match_migrations(database_url):
    with create_engine(database_url).connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []


def test_fault_goes_through_the_whole_alarm_cycle(client, plant):
    plant.send(120)
    assert client.get("/api/alarms").json() == []

    plant.send(20, vibration=3.0)
    [alarm] = client.get("/api/alarms").json()
    assert (alarm["variable"], alarm["level"], alarm["criticalAt"]) == ("vibration", "warning", None)

    plant.send(5, vibration=5.0)
    [alarm] = client.get("/api/alarms").json()
    assert alarm["level"] == "critical"
    assert alarm["criticalAt"] > alarm["openedAt"]

    plant.send(40)
    [alarm] = client.get("/api/alarms").json()
    assert alarm["closedAt"]
    assert client.get("/api/alarms?only_open=true").json() == []


def test_repeated_message_is_stored_once(client, plant):
    plant.send()
    plant.tick = 0
    plant.send()
    assert len(client.get("/api/machines/MOT-01/readings").json()) == 1
    assert client.get("/api/health").json()["readings"]["duplicated"] == 1


@pytest.mark.parametrize("payload", [
    b"no es json",
    b'{"ts": "2026-01-01T00:00:00Z", "temperature": 60}',
    b'{"ts": "2026-01-01T00:00:00Z", "temperature": -5, "vibration": 2, "current": 18}',
    b'{"ts": "2026-01-01T00:00:00Z", "temperature": NaN, "vibration": 2, "current": 18}',
    b'{"ts": "2026-01-01T00:00:00", "temperature": 60, "vibration": 2, "current": 18}',
    b'{"ts": "2999-01-01T00:00:00Z", "temperature": 60, "vibration": 2, "current": 18}',
])
def test_invalid_messages_are_rejected_and_the_next_one_is_stored(client, plant, payload):
    plant.ingest.handle("MOT-01", payload)
    plant.send()
    counters = client.get("/api/health").json()["readings"]
    assert (counters["rejected"], counters["stored"]) == (1, 1)


def test_unknown_machine_is_rejected(client, plant):
    plant.send(machine="NO-EXISTE")
    assert plant.ingest.counters.rejected == 1


def test_restart_keeps_baseline_and_open_alarm(client, plant):
    plant.send(120)
    plant.send(20, vibration=3.0)
    restarted = Plant(Ingest(client.app.state.sessions), plant.tick)

    restarted.send(5, vibration=3.0)  # la alarma ya está abierta: no se duplica
    assert len(client.get("/api/alarms").json()) == 1
    restarted.send(40)
    assert client.get("/api/alarms").json()[0]["closedAt"]


def test_restart_continues_learning(client, plant):
    plant.send(70)
    restarted = Plant(Ingest(client.app.state.sessions), plant.tick)
    restarted.send(50)
    motor = client.get("/api/panel").json()["machines"][0]
    assert motor["variables"][0]["mean"] == pytest.approx(62, abs=0.1)


def test_keeps_working_after_a_database_failure(client, plant, monkeypatch):
    plant.send(120)
    with monkeypatch.context() as m:
        m.setattr(plant.ingest, "sessions", None)
        plant.send(3)
    assert plant.ingest.counters.failed == 3
    plant.send(20, vibration=3.0)
    assert len(client.get("/api/alarms").json()) == 1


def test_acknowledge_is_idempotent(client, plant):
    plant.send(3, vibration=9.0)
    alarm_id = client.get("/api/alarms").json()[0]["id"]
    first = client.post(f"/api/alarms/{alarm_id}/ack").json()["acknowledgedAt"]
    assert first
    assert client.post(f"/api/alarms/{alarm_id}/ack").json()["acknowledgedAt"] == first
    assert client.post("/api/alarms/999/ack").status_code == 404


def test_readings_filter_and_order(client, plant):
    plant.send(10)
    rows = client.get("/api/machines/MOT-01/readings?limit=3").json()
    assert len(rows) == 3
    assert [r["ts"] for r in rows] == sorted(r["ts"] for r in rows)
    assert client.get("/api/machines/XXX/readings").status_code == 404
    assert client.get("/api/machines/MOT-01/readings?limit=0").status_code == 422


def test_fault_button_needs_a_connection(client):
    body = {"machineId": "MOT-01", "kind": "jam"}
    assert client.post("/api/simulator/faults", json=body).status_code == 503
    assert client.post("/api/simulator/faults", json={**body, "machineId": "X"}).status_code == 404
    assert client.post("/api/simulator/faults", json={**body, "kind": "x"}).status_code == 422
