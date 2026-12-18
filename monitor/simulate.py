"""Hace de planta: publica por MQTT lo que publicarían los sensores reales.

    python -m monitor.simulate
"""

import json
import logging
import random
import time
from datetime import UTC, datetime
from threading import Lock

from . import topics
from .config import config
from .domain.machines import MACHINES
from .domain.simulator import FAULTS, MachineSimulator
from .mqtt import connect

log = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Primera falla escalonada: si arrancaran juntas, las cuatro máquinas fallarían a la vez.
    plant = {m.id: MachineSimulator(m, first_fault_after=random.randint(200, 1200))
             for m in MACHINES.values()}
    lock = Lock()  # los pedidos de falla llegan por el hilo de MQTT

    def on_command(machine_id: str, payload: bytes) -> None:
        kind = payload.decode(errors="replace")
        if machine_id in plant and kind in FAULTS:
            with lock:
                started = plant[machine_id].start_fault(kind)
            log.info("Falla %s en %s: %s", kind, machine_id, "iniciada" if started else "ya había una")

    client = connect("simulador", topics.COMMANDS, on_command)
    while True:
        started = time.monotonic()
        for machine_id, simulator in plant.items():
            with lock:
                values = simulator.next()
            message = {"ts": datetime.now(UTC).isoformat(), **values}
            client.publish(topics.readings(machine_id), json.dumps(message), qos=1)
        time.sleep(max(0, config.period - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
