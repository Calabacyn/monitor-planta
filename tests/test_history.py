import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

from tests.test_integration import START, Plant


@pytest.fixture
def plant(client):
    return Plant(client.app.state.ingest)


def window(**extra):
    return {"since": (START - timedelta(minutes=1)).isoformat(), "until": datetime.now(UTC).isoformat(), **extra}


def fault(plant):
    """Aprende, avisa, pasa el límite y vuelve a la normalidad: una falla completa."""
    plant.send(120)
    plant.send(20, vibration=3.0)
    plant.send(30, vibration=5.0)
    plant.send(60)


def test_diagnosis_is_saved_and_can_be_corrected(client, plant):
    fault(plant)
    alarm_id = client.get("/api/alarms").json()[0]["id"]
    saved = client.put(f"/api/alarms/{alarm_id}/diagnosis",
                       json={"outcome": "real", "cause": "bearing", "note": "  Se cambió el rodamiento  "}).json()
    assert (saved["outcome"], saved["cause"], saved["note"]) == ("real", "bearing", "Se cambió el rodamiento")
    assert saved["diagnosedAt"]
    fixed = client.put(f"/api/alarms/{alarm_id}/diagnosis", json={"outcome": "false"}).json()
    assert (fixed["outcome"], fixed["cause"], fixed["note"]) == ("false", None, None)


@pytest.mark.parametrize("body", [
    {"outcome": "false", "cause": "bearing"},
    {"outcome": "quizás"},
    {"outcome": "real", "cause": "otra cosa"},
    {"outcome": "real", "note": "x" * 501},
])
def test_invalid_diagnosis_is_rejected(client, plant, body):
    fault(plant)
    alarm_id = client.get("/api/alarms").json()[0]["id"]
    assert client.put(f"/api/alarms/{alarm_id}/diagnosis", json=body).status_code == 422
    assert client.put("/api/alarms/999/diagnosis", json={"outcome": "real"}).status_code == 404


def test_alarm_filters_and_total(client, plant):
    fault(plant)
    response = client.get("/api/alarms", params=window(diagnosis="pending"))
    assert response.headers["X-Total-Count"] == "1"
    alarm_id = response.json()[0]["id"]
    client.put(f"/api/alarms/{alarm_id}/diagnosis", json={"outcome": "real"})
    assert client.get("/api/alarms", params=window(diagnosis="pending")).json() == []
    assert len(client.get("/api/alarms", params=window(diagnosis="real", machine="MOT-01")).json()) == 1
    assert client.get("/api/alarms", params=window(level="warning")).json() == []
    assert client.get("/api/alarms", params={"machine": "XXX"}).status_code == 404


def test_minutes_summary_is_correct_and_idempotent(client, plant):
    plant.send(150)
    ingest = plant.ingest
    ingest.rollup()
    ingest.rollup()
    data = client.get("/api/machines/MOT-01/series", params=window(points=1000)).json()
    assert data["bucket"] == 60
    assert sum(1 for _ in data["times"]) == 3  # 150 lecturas de un segundo caen en 3 minutos
    temperature = data["variables"][0]
    assert temperature["avg"][0] == pytest.approx(62, abs=0.06)
    assert temperature["min"][0] == pytest.approx(61.95)
    assert temperature["max"][0] == pytest.approx(62.05)


def test_history_counts_the_failure(client, plant):
    fault(plant)
    plant.ingest.rollup()
    summary = client.get("/api/history", params=window()).json()
    motor = summary["machines"][0]
    assert (motor["failures"], motor["early"], motor["pending"]) == (1, 1, 1)
    assert 0 < motor["availability"] < 1
    assert motor["mttr"] > 0
    assert summary["plant"]["failures"] == 1
    series = client.get("/api/machines/MOT-01/series", params=window()).json()
    assert len(series["failures"]) == 1


@pytest.mark.parametrize("params", [
    {"since": "2026-01-02T00:00:00Z", "until": "2026-01-01T00:00:00Z"},
    {"since": "2026-01-01T00:00:00Z", "until": "2026-03-01T00:00:00Z"},
])
def test_invalid_periods_are_rejected(client, params):
    assert client.get("/api/history", params=params).status_code == 422


def test_csv_exports(client, plant):
    fault(plant)
    alarms = list(csv.reader(io.StringIO(client.get("/api/alarms.csv", params=window()).text)))
    assert alarms[0][:3] == ["id", "maquina", "variable"]
    assert len(alarms) == 2
    response = client.get("/api/machines/MOT-01/readings.csv", params=window())
    assert response.headers["content-disposition"].endswith('lecturas-MOT-01.csv"')
    readings = list(csv.reader(io.StringIO(response.text)))
    assert readings[0] == ["momento", "temperature", "vibration", "current"]
    assert len(readings) == 1 + 230
