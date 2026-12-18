"""Graba una corrida simulada para la demo estática (panel/demo.json).

Cada lectura representa un minuto. Como en la simulación se sabe qué fallas fueron reales,
la demo trae las alarmas ya diagnosticadas, un rato después de cerrarse.

    python -m monitor.record_demo
"""

import json
from pathlib import Path

from .domain.detector import Event, Level, Settings, VariableDetector
from .domain.machines import LABELS, MACHINES, VARIABLES
from .domain.reliability import AlarmFacts, combine, failures, summarize
from .domain.simulator import MachineSimulator

READINGS = 1500
HOUR = 60  # lecturas por hora
DIAGNOSED_AFTER = 20  # lecturas entre el cierre y el diagnóstico
OUTPUT = Path(__file__).parent.parent / "panel" / "demo.json"


def hourly(values: list[float]) -> dict:
    chunks = [values[i:i + HOUR] for i in range(0, len(values), HOUR)]
    return {"avg": [round(sum(c) / len(c), 3) for c in chunks],
            "min": [min(c) for c in chunks], "max": [max(c) for c in chunks]}


def record(readings: int = READINGS) -> dict:
    settings = Settings()
    machines, alarms, history, series = [], [], [], {}
    for number, m in enumerate(MACHINES.values()):
        sim = MachineSimulator(m, f"demo-{number}", settings.learning)
        detectors = {v: VariableDetector(m.specs[v].limit, settings) for v in VARIABLES}
        values = {v: [] for v in VARIABLES}
        baselines, opened, own = {}, {}, []
        for i in range(readings):
            reading = sim.next()
            for v, detector in detectors.items():
                values[v].append(round(reading[v], 2))
                event = detector.update(reading[v])
                if detector.baseline and v not in baselines:
                    baselines[v] = (i, detector.baseline)
                critical = detector.level == Level.CRITICAL
                if event == Event.OPENED:
                    real = sim.fault is not None
                    opened[v] = {"machineId": m.id, "variable": v, "value": reading[v], "openedAt": i,
                                 "criticalAt": i if critical else None, "closedAt": None,
                                 "outcome": "real" if real else "false", "cause": sim.fault.kind if real else None}
                    own.append(opened[v])
                elif event == Event.ESCALATED:
                    opened[v]["criticalAt"] = i
                elif event == Event.CLOSED:
                    opened[v]["closedAt"] = i
        for a in own:
            a["diagnosedAt"] = a["closedAt"] + DIAGNOSED_AFTER if a["closedAt"] is not None else None
        # Los indicadores usan la corrida completa, con todos los diagnósticos ya hechos.
        facts = [AlarmFacts(a["openedAt"] * 60, None if a["criticalAt"] is None else a["criticalAt"] * 60,
                            None if a["closedAt"] is None else a["closedAt"] * 60, a["outcome"]) for a in own]
        history.append({"id": m.id, "name": m.name, **summarize(facts, readings * 60, 0, readings * 60)})
        series[m.id] = {
            "failures": [[f.start // 60, None if f.end is None else f.end // 60] for f in failures(facts)],
            "variables": [{"key": v, "label": LABELS[v][0], "unit": LABELS[v][1], "limit": m.specs[v].limit,
                           **hourly(values[v])} for v in VARIABLES],
        }
        alarms += own
        machines.append({
            "id": m.id, "name": m.name, "kind": m.kind,
            "variables": [{
                "key": v, "label": LABELS[v][0], "unit": LABELS[v][1], "limit": m.specs[v].limit,
                "learnedAt": baselines[v][0], "mean": round(baselines[v][1].mean, 3),
                "std": round(baselines[v][1].std, 4), "values": values[v],
            } for v in VARIABLES],
        })
    alarms.sort(key=lambda a: a["openedAt"])
    for number, alarm in enumerate(alarms, 1):
        alarm["id"] = number
    return {"readings": readings, "learning": settings.learning, "threshold": settings.threshold,
            "machines": machines, "alarms": alarms,
            "history": {"plant": combine(history), "machines": history, "series": series}}


if __name__ == "__main__":
    demo = record()
    OUTPUT.write_text(json.dumps(demo, separators=(",", ":")), encoding="utf-8")
    plant = demo["history"]["plant"]
    print(f"{OUTPUT.name}: {OUTPUT.stat().st_size // 1024} KB, {len(demo['alarms'])} alarmas, "
          f"{plant['failures']} fallas, {plant['real']} reales y {plant['false']} falsas")
