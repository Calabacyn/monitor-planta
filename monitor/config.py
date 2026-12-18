from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MONITOR_")

    database_url: str = "postgresql+psycopg://monitor:monitor-local@127.0.0.1:5433/monitor"
    mqtt_host: str = "127.0.0.1"
    mqtt_port: int = 1884
    period: float = 1.0  # segundos entre lecturas del simulador
    simulator_controls: bool = True  # permite provocar fallas desde el panel
    retention_days: int = 7


config = Config()
