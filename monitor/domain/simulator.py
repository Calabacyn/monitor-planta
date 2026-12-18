"""Simulador de una máquina: funcionamiento normal, fallas que avanzan y reparación.

No conoce MQTT ni la base: solo genera lecturas. Por eso se usa igual en vivo,
en la evaluación y en las pruebas.
"""

import random
from dataclasses import dataclass

from .machines import VARIABLES, Machine


@dataclass(frozen=True)
class FaultKind:
    main: str  # variable que termina pasando el límite
    weights: dict[str, float]  # cuánto afecta a cada variable (1 = llega al límite)
    duration: tuple[int, int]  # lecturas entre el inicio y el límite
    shape: float  # 1 = avance parejo; más alto = lento al principio y rápido al final


FAULTS: dict[str, FaultKind] = {
    "bearing": FaultKind("vibration", {"vibration": 1.0, "temperature": 0.45}, (90, 240), 2.0),
    "cooling": FaultKind("temperature", {"temperature": 1.0, "current": 0.15}, (80, 200), 1.0),
    "jam": FaultKind("current", {"current": 1.0, "temperature": 0.35, "vibration": 0.3}, (8, 40), 1.0),
}

HOLD = 25  # lecturas que la máquina sigue en falla antes de que la reparen
SPIKE_PROBABILITY = 0.0005  # lectura aislada errónea del sensor


@dataclass
class ActiveFault:
    kind: str
    duration: int
    severity: float
    elapsed: int = 0

    @property
    def progress(self) -> float:
        return min(1.0, self.elapsed / self.duration)


class MachineSimulator:
    def __init__(self, machine: Machine, seed: int | None = None, first_fault_after: int = 200,
                 fault_every: tuple[int, int] = (150, 400)):
        self.machine = machine
        self.random = random.Random(seed)
        self.fault_every = fault_every
        self.fault: ActiveFault | None = None
        self.load = 0.0
        self._until_fault = first_fault_after + self.random.randint(*fault_every)

    def start_fault(self, kind: str) -> bool:
        """Inicia una falla. Devuelve False si ya había una en curso."""
        if self.fault:
            return False
        spec = FAULTS[kind]
        self.fault = ActiveFault(kind, self.random.randint(*spec.duration), self.random.uniform(1.05, 1.2))
        return True

    def next(self) -> dict[str, float]:
        self._advance_fault()
        # La carga de trabajo cambia despacio y mueve todas las variables juntas.
        self.load = max(-1.5, min(1.5, 0.98 * self.load + self.random.gauss(0, 0.1)))
        return {v: self._value(v) for v in VARIABLES}

    def _advance_fault(self) -> None:
        if self.fault:
            self.fault.elapsed += 1
            if self.fault.elapsed > self.fault.duration + HOLD:
                self.fault = None
                self._until_fault = self.random.randint(*self.fault_every)
            return
        self._until_fault -= 1
        if self._until_fault <= 0:
            self.start_fault(self.random.choice(list(FAULTS)))

    def _value(self, variable: str) -> float:
        spec = self.machine.specs[variable]
        value = spec.base + spec.load_effect * self.load + self.random.gauss(0, spec.noise)
        if self.fault:
            kind = FAULTS[self.fault.kind]
            weight = kind.weights.get(variable, 0)
            value += weight * self.fault.severity * (spec.limit - spec.base) * self.fault.progress**kind.shape
        if self.random.random() < SPIKE_PROBABILITY:
            value += (spec.limit - spec.base) * 1.5
        return round(max(0.0, value), 3)
