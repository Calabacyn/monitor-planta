READINGS = "planta/+/lecturas"
COMMANDS = "planta/+/simulador/falla"


def readings(machine_id: str) -> str:
    return f"planta/{machine_id}/lecturas"


def command(machine_id: str) -> str:
    return f"planta/{machine_id}/simulador/falla"


def machine_of(topic: str) -> str:
    return topic.split("/")[1]
