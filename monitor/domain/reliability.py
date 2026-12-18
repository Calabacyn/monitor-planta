"""Indicadores de mantenimiento a partir de las alarmas.

Definiciones (todo en segundos):
- Falla: período en que la máquina estuvo en alarma crítica. Si varias variables se pasan
  del límite a la vez, cuenta como una sola falla. Las alarmas descartadas como falsas no cuentan.
- Tiempo observado: minutos en que llegaron lecturas. Si la máquina no mandaba datos, no se cuenta.
- Disponibilidad: parte del tiempo observado que la máquina no estuvo en falla.
- MTBF: tiempo medio entre fallas = (observado - en falla) / fallas.
- MTTR: tiempo medio desde que pasa el límite hasta que vuelve a la normalidad.
"""

from dataclasses import dataclass
from statistics import fmean, median


@dataclass(frozen=True)
class AlarmFacts:
    opened: float
    critical: float | None
    closed: float | None
    outcome: str | None  # "real", "false" o None si nadie la revisó


@dataclass
class Failure:
    start: float
    end: float | None  # None: sigue en falla
    warned: float  # primer aviso de las alarmas que la componen


def failures(alarms: list[AlarmFacts]) -> list[Failure]:
    """Une los períodos críticos que se superponen."""
    spans = sorted((a.critical, a.closed, a.opened) for a in alarms
                   if a.critical is not None and a.outcome != "false")
    merged: list[Failure] = []
    for start, end, opened in spans:
        last = merged[-1] if merged else None
        if last and (last.end is None or start <= last.end):
            last.end = None if last.end is None or end is None else max(last.end, end)
            last.warned = min(last.warned, opened)
        else:
            merged.append(Failure(start, end, opened))
    return merged


def summarize(alarms: list[AlarmFacts], observed: float, since: float, until: float) -> dict:
    found = [f for f in failures(alarms) if since <= f.start < until]
    downtime = sum(min(f.end if f.end is not None else until, until) - max(f.start, since)
                   for f in failures(alarms) if f.start < until and (f.end is None or f.end > since))
    downtime = min(downtime, observed)
    repaired = [f.end - f.start for f in found if f.end is not None]
    leads = [f.start - f.warned for f in found]
    in_range = [a for a in alarms if since <= a.opened < until]
    real = sum(a.outcome == "real" for a in in_range)
    false = sum(a.outcome == "false" for a in in_range)
    return {
        "observed": observed,
        "downtime": downtime,
        "alarms": len(in_range),
        "failures": len(found),
        "availability": 1 - downtime / observed if observed else None,
        "mtbf": (observed - downtime) / len(found) if found and observed else None,
        "mttr": fmean(repaired) if repaired else None,
        "early": sum(lead > 0 for lead in leads),
        "medianLead": median(leads) if leads else None,
        "real": real,
        "false": false,
        "pending": sum(a.outcome is None and a.closed is not None for a in in_range),
        "precision": real / (real + false) if real + false else None,
    }


def combine(machines: list[dict]) -> dict:
    """Totales de la planta a partir de los resúmenes por máquina."""
    total = {k: sum(m[k] for m in machines)
             for k in ("observed", "downtime", "alarms", "failures", "early", "real", "false", "pending")}
    repaired = [(m["mttr"], m["failures"]) for m in machines if m["mttr"] is not None]
    weight = sum(n for _, n in repaired)
    judged = total["real"] + total["false"]
    return {
        **total,
        "availability": 1 - total["downtime"] / total["observed"] if total["observed"] else None,
        "mtbf": (total["observed"] - total["downtime"]) / total["failures"]
        if total["failures"] and total["observed"] else None,
        "mttr": sum(t * n for t, n in repaired) / weight if weight else None,
        "medianLead": None,  # la mediana de la planta no sale de las medianas por máquina
        "precision": total["real"] / judged if judged else None,
    }
