"""Mide el detector contra fallas simuladas, donde se sabe exactamente cuándo empieza cada una.

El umbral se elige mirando solo las corridas de ajuste; los resultados que se informan
salen de otras corridas, que no se usaron para elegir nada.

    python -m monitor.evaluation
"""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import median

from .domain.detector import Event, Level, Settings, VariableDetector
from .domain.machines import MACHINES, VARIABLES, Machine
from .domain.simulator import FAULTS, MachineSimulator

TUNING_SEEDS = range(1, 6)
TEST_SEEDS = range(100, 110)
READINGS = 30 * 24 * 60  # un mes con una lectura por minuto
FAULT_EVERY = (800, 2400)
THRESHOLDS = (2.0, 2.5, 3.0, 3.5, 4.0, 4.5)
MAX_FALSE_PER_MACHINE_MONTH = 1.0
OUTPUT = Path(__file__).parent.parent / "panel" / "evaluation.json"


@dataclass
class FaultResult:
    kind: str
    warned_at: int | None = None  # lecturas desde el inicio de la falla hasta el primer aviso
    limit_at: int | None = None  # ídem hasta que la alarma por límite fijo se habría disparado


@dataclass
class Result:
    faults: list[FaultResult] = field(default_factory=list)
    false_alarms: int = 0
    machine_months: int = 0

    def add(self, other: "Result") -> None:
        self.faults += other.faults
        self.false_alarms += other.false_alarms
        self.machine_months += other.machine_months

    @property
    def false_rate(self) -> float:
        return self.false_alarms / self.machine_months


def run(machine: Machine, seed: str, settings: Settings, readings: int = READINGS) -> Result:
    sim = MachineSimulator(machine, seed, settings.learning, FAULT_EVERY)
    detectors = {v: VariableDetector(machine.specs[v].limit, settings) for v in VARIABLES}
    result = Result(machine_months=1)
    current: FaultResult | None = None
    active = None

    for _ in range(readings):
        values = sim.next()
        if sim.fault is not active:
            active = sim.fault
            if active:
                current = FaultResult(active.kind)
                result.faults.append(current)
        for variable, detector in detectors.items():
            event = detector.update(values[variable])
            if not active:
                if event == Event.OPENED:
                    result.false_alarms += 1
                continue
            if event == Event.OPENED and current.warned_at is None:
                current.warned_at = active.elapsed
            reached_limit = event in (Event.OPENED, Event.ESCALATED) and detector.level == Level.CRITICAL
            if reached_limit and current.limit_at is None:
                current.limit_at = active.elapsed
    # La última falla puede quedar cortada por el fin de la corrida.
    if active:
        result.faults.pop()
    return result


def evaluate(seeds, settings: Settings, readings: int = READINGS) -> Result:
    total = Result()
    for seed in seeds:
        for machine in MACHINES.values():
            total.add(run(machine, f"{machine.id}-{seed}", settings, readings))
    return total


def summarize(faults: list[FaultResult]) -> dict:
    lead = [f.limit_at - f.warned_at for f in faults if f.warned_at is not None and f.limit_at is not None]
    early = [x for x in lead if x > 0]
    return {
        "faults": len(faults),
        "detected": sum(f.warned_at is not None for f in faults),
        "early": len(early),
        "earlyPct": round(100 * len(early) / len(faults), 1) if faults else 0,
        "medianLead": median(lead) if lead else 0,
    }


def main() -> None:
    print("Ajuste (corridas 1 a 5)")
    print("umbral  antes del límite  anticipación  falsas por máquina y mes")
    chosen = None
    for threshold in THRESHOLDS:
        settings = replace(Settings(), threshold=threshold)
        result = evaluate(TUNING_SEEDS, settings)
        s = summarize(result.faults)
        print(f"{threshold:>6}  {s['earlyPct']:>15} %  {s['medianLead']:>12}  {result.false_rate:>10.2f}")
        # El umbral más sensible que no pase el tope de falsas alarmas.
        if chosen is None and result.false_rate <= MAX_FALSE_PER_MACHINE_MONTH:
            chosen = threshold
    print(f"\nUmbral elegido: {chosen} (configurado: {Settings().threshold})")

    result = evaluate(TEST_SEEDS, replace(Settings(), threshold=chosen))
    report = {
        "threshold": chosen,
        "machineMonths": result.machine_months,
        "falseAlarms": result.false_alarms,
        "falsePerMachineMonth": round(result.false_rate, 2),
        "overall": summarize(result.faults),
        "byKind": {k: summarize([f for f in result.faults if f.kind == k]) for k in FAULTS},
    }
    OUTPUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nPrueba (corridas 100 a 109) -> {OUTPUT.name}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
