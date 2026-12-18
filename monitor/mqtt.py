"""Conexión MQTT. La biblioteca se reconecta sola; al reconectar hay que volver a suscribirse."""

import logging
from collections.abc import Callable

import paho.mqtt.client as paho

from .config import config
from .topics import machine_of

log = logging.getLogger(__name__)


def connect(client_id: str, topic: str, handler: Callable[[str, bytes], None]) -> paho.Client:
    """Se conecta en segundo plano y entrega cada mensaje como (id de máquina, contenido)."""
    # Sin sesión limpia, el broker guarda los mensajes mientras el cliente está caído.
    client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=False)

    def on_connect(client, _userdata, _flags, reason, _properties):
        if reason.is_failure:
            log.error("MQTT rechazó la conexión: %s", reason)
            return
        client.subscribe(topic, qos=1)
        log.info("Conectado a MQTT, escuchando %s", topic)

    client.on_connect = on_connect
    client.on_message = lambda _c, _u, message: handler(machine_of(message.topic), message.payload)
    client.connect_async(config.mqtt_host, config.mqtt_port)
    client.loop_start()
    return client
