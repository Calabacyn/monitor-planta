"""Detección temprana de fallas, una variable por vez.

1. Aprende: con las primeras lecturas calcula la media y el desvío de "lo normal".
2. Vigila: pasa cada lectura a desvíos respecto de esa media y la suaviza con una
   media móvil exponencial (EWMA), que ignora el ruido y acumula los corrimientos.
3. Avisa: ADVERTENCIA si el valor suavizado se mantiene por encima del umbral;
   CRÍTICA si la lectura supera el límite de seguridad de la máquina.
"""

from dataclasses import dataclass
from enum import StrEnum
from statistics import fmean, stdev


class Level(StrEnum):
    WARNING = "warning"
    CRITICAL = "critical"


class Event(StrEnum):
    OPENED = "opened"
    ESCALATED = "escalated"
    CLOSED = "closed"


@dataclass(frozen=True)
class Settings:
    learning: int = 120  # lecturas para aprender lo normal
    smoothing: float = 0.2  # peso de la lectura nueva en la EWMA
    threshold: float = 4.0  # desvíos a partir de los cuales se avisa
    confirm: int = 3  # lecturas seguidas sobre el umbral para avisar
    confirm_limit: int = 2  # lecturas seguidas sobre el límite (una sola puede ser error del sensor)
    recover: int = 10  # lecturas seguidas en zona normal para cerrar la alarma
    clip: float = 6.0  # tope por lectura, para que un pico aislado no dispare un aviso


@dataclass(frozen=True)
class Baseline:
    mean: float
    std: float


class VariableDetector:
    def __init__(self, limit: float, settings: Settings | None = None, baseline: Baseline | None = None,
                 level: Level | None = None):
        self.limit = limit
        self.settings = settings or Settings()
        self.baseline = baseline
        self.level = level
        self.score = 0.0
        self._learned: list[float] = []
        self._over_threshold = self._over_limit = self._calm = 0

    @property
    def learned(self) -> int:
        return self.settings.learning if self.baseline else len(self._learned)

    def warm_up(self, values: list[float]) -> None:
        """Recupera el estado interno con lecturas ya guardadas, sin generar eventos."""
        for value in values:
            if self.baseline:
                self._smooth(value)
            else:
                self._learn(value)

    def update(self, value: float) -> Event | None:
        if self.baseline is None:
            self._learn(value)
        else:
            self._smooth(value)
        s = self.settings

        # El límite de seguridad rige siempre, también mientras aprende.
        self._over_limit = self._over_limit + 1 if value >= self.limit else 0
        self._over_threshold = self._over_threshold + 1 if self.score > s.threshold else 0
        calm = value < self.limit and self.score < s.threshold / 2
        self._calm = self._calm + 1 if calm else 0

        if self._over_limit >= s.confirm_limit and self.level != Level.CRITICAL:
            event = Event.ESCALATED if self.level else Event.OPENED
            self.level = Level.CRITICAL
            return event
        if self._over_threshold >= s.confirm and self.level is None:
            self.level = Level.WARNING
            return Event.OPENED
        if self.level and self._calm >= s.recover:
            self.level = None
            return Event.CLOSED
        return None

    def _learn(self, value: float) -> None:
        if value >= self.limit:
            return  # una lectura fuera de límite nunca es "lo normal"
        self._learned.append(value)
        if len(self._learned) >= self.settings.learning:
            # El piso evita dividir por cero si el sensor manda siempre lo mismo.
            std = max(stdev(self._learned), abs(self.limit) * 0.001)
            self.baseline = Baseline(fmean(self._learned), std)
            self._learned.clear()

    def _smooth(self, value: float) -> None:
        s = self.settings
        z = (value - self.baseline.mean) / self.baseline.std
        z = max(-s.clip, min(s.clip, z))
        self.score += s.smoothing * (z - self.score)
