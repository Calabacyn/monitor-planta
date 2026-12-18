"""Catálogo de la planta: qué máquinas hay, qué se les mide y hasta dónde pueden llegar."""

from dataclasses import dataclass

VARIABLES = ("temperature", "vibration", "current")

LABELS = {
    "temperature": ("Temperatura", "°C"),
    "vibration": ("Vibración", "mm/s"),
    "current": ("Consumo", "A"),
}


@dataclass(frozen=True)
class VariableSpec:
    base: float  # valor típico funcionando bien
    noise: float  # desvío del ruido del sensor
    load_effect: float  # cuánto se mueve con la carga de trabajo
    limit: float  # límite de seguridad: de acá en más la alarma es crítica


@dataclass(frozen=True)
class Machine:
    id: str
    name: str
    kind: str
    specs: dict[str, VariableSpec]


MACHINES: dict[str, Machine] = {
    m.id: m
    for m in (
        Machine("MOT-01", "Motor principal", "motor", {
            "temperature": VariableSpec(62, 0.6, 1.5, 85),
            "vibration": VariableSpec(2.1, 0.12, 0.10, 4.5),
            "current": VariableSpec(18, 0.4, 0.8, 26),
        }),
        Machine("BOM-01", "Bomba de agua", "pump", {
            "temperature": VariableSpec(48, 0.5, 1.2, 70),
            "vibration": VariableSpec(1.6, 0.10, 0.08, 3.8),
            "current": VariableSpec(11, 0.3, 0.5, 16),
        }),
        Machine("CIN-01", "Cinta transportadora", "conveyor", {
            "temperature": VariableSpec(41, 0.5, 1.0, 60),
            "vibration": VariableSpec(2.8, 0.18, 0.20, 5.6),
            "current": VariableSpec(7.5, 0.25, 0.6, 12),
        }),
        Machine("COM-01", "Compresor de aire", "compressor", {
            "temperature": VariableSpec(74, 0.8, 1.8, 98),
            "vibration": VariableSpec(3.2, 0.20, 0.18, 6.3),
            "current": VariableSpec(24, 0.5, 1.0, 33),
        }),
    )
}
