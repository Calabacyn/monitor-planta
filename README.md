# Monitor de planta

Monitoreo de máquinas industriales con **detección temprana de fallas**: aprende cómo trabaja cada máquina cuando está bien y avisa cuando empieza a desviarse, antes de que llegue al límite de seguridad.

Los datos son **simulados**: un programa hace de planta y publica por MQTT lo que publicarían los sensores.

**Demo:** https://calabacyn.github.io/monitor-planta/ (una corrida grabada de 25 horas, sin servidor de por medio).

![Panel con el estado de la planta](docs/panel.jpg)

## Resultados

Como las fallas son simuladas, se sabe en qué lectura empieza cada una y se puede medir el detector. La comparación es contra lo más simple, una alarma que suena al llegar al límite.

| Falla | Casos | Avisó antes del límite | Anticipación mediana |
|---|---|---|---|
| Rodamiento | 332 | 100 % | 71 lecturas |
| Refrigeración | 321 | 100 % | 98 lecturas |
| Atasco | 320 | 97,8 % | 13 lecturas |
| **Todas** | **973** | **99,3 %** | **65 lecturas** |

Falsas alarmas: 18 en 40 meses de máquina (0,45 por máquina y mes), con una lectura por minuto.

El umbral se eligió con unas corridas y estos números salen de otras. Se reproducen con `python -m monitor.evaluation`.

**Qué no demuestran:** el simulador y el detector los hice yo, y las fallas simuladas son más prolijas que las reales. No hay, por ejemplo, cambios de temperatura ambiente entre el día y la noche. En una planta real habría que volver a medir y ajustar.

## Cómo funciona

```
simulador ──MQTT──▶ Mosquitto ──MQTT──▶ servicio en Python ──▶ PostgreSQL
(hace de planta)                        valida · detecta · API      │
                                                 ▲                  │
                                                 └── panel web ◀────┘
```

**Detección, por máquina y variable (temperatura, vibración y consumo):**

1. **Aprende.** Con las primeras 120 lecturas calcula la media y el desvío de lo normal.
2. **Vigila.** Pasa cada lectura a desvíos respecto de esa media y la suaviza con una media móvil exponencial (EWMA), que reduce el ruido y deja ver los corrimientos sostenidos.
3. **Avisa.** *Advertencia* si el valor suavizado sigue sobre el umbral durante 3 lecturas; *crítica* si la medición pasa el límite de seguridad 2 veces seguidas.

Elegí un método estadístico y no un modelo entrenado porque no necesita ejemplos de fallas y cada aviso se puede explicar con un número.

**Después de la alarma.** Quien revisa la máquina cierra cada alarma con un diagnóstico: *falla real* (con su causa: rodamiento, refrigeración, atasco u otra) o *falsa alarma*, y una nota. Con eso el historial mide, para el período elegido (24 horas, 7 o 30 días):

| Indicador | Cómo se calcula |
|---|---|
| Disponibilidad | tiempo con datos sin estar en falla ÷ tiempo con datos |
| Fallas | tramos en estado crítico (los superpuestos cuentan una vez), sin los marcados como falsa alarma |
| MTBF | tiempo de funcionamiento ÷ cantidad de fallas |
| MTTR | duración media de una falla, desde que pasa el límite hasta que vuelve a la normalidad |
| Aviso anticipado | fallas que tuvieron una advertencia antes de llegar al límite |
| Precisión confirmada | fallas reales ÷ alarmas diagnosticadas |

Las lecturas crudas se guardan 7 días; un resumen por minuto (promedio, mínimo y máximo), 90 días. Las alarmas y las lecturas se exportan en CSV.

## Decisiones

- **Mensajes repetidos.** MQTT con QoS 1 puede entregar dos veces el mismo mensaje. La clave de la tabla es (máquina, momento), así que el repetido se descarta.
- **Una transacción por lectura.** La lectura y su efecto sobre las alarmas se guardan juntos o no se guardan.
- **Una sola alarma abierta por variable**, garantizada con un índice único parcial de PostgreSQL.
- **Reinicios.** Lo aprendido y las alarmas abiertas están en la base; el servicio los recupera al arrancar.
- **Resumen por minuto idempotente.** Cada 30 s se recalculan los últimos 10 minutos con un upsert: si el servicio se corta, al volver se pone al día sin duplicar.
- **Mensajes inválidos.** Se rechazan y se cuentan en `/api/health`, sin frenar al resto.
- **El núcleo no depende de nada.** El detector y el simulador (`monitor/domain`) no conocen la base ni la red: el mismo código corre en vivo, en la evaluación y en las pruebas.

**Límites conocidos:** el estado del detector vive en memoria, así que el servicio corre en un solo proceso. Lo normal se aprende una sola vez; si una máquina cambia su forma de trabajo, hay que borrar su línea de base. Mosquitto acepta conexiones sin usuario y solo se publica en la propia computadora: con sensores reales hacen falta credenciales y TLS.

## Stack

Python 3.13 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 17 · MQTT (Mosquitto, paho-mqtt) · pytest · Ruff · Docker · GitHub Actions · JavaScript sin frameworks

## Correrlo en local

Solo hace falta Docker:

```bash
git clone https://github.com/Calabacyn/monitor-planta.git
cd monitor-planta
docker compose up -d --build
```

- Panel: http://localhost:8100
- Documentación de la API: http://localhost:8100/docs
- Demo grabada, sin servidor de por medio: http://localhost:8100/?demo

Las máquinas tardan dos minutos en aprender. Después, los botones de **Simular falla** permiten ver cuánto antes del límite llega el aviso.

Para empezar de cero: `docker compose down -v`.

### Pruebas

```bash
python -m venv .venv
.venv/Scripts/activate          # en Linux o Mac: source .venv/bin/activate
pip install -e ".[dev]"
docker compose up -d db
pytest
```

Las de integración usan PostgreSQL real, en una base aparte que se crea y se borra sola. Cubren el ciclo completo de una alarma, los mensajes repetidos e inválidos, los reinicios y las fallas de la base.

## Conectar un sensor real

Cualquier equipo que publique por MQTT sirve, por ejemplo un ESP32. Hay que dar de alta la máquina en `monitor/domain/machines.py` y publicar en `planta/<máquina>/lecturas`:

```json
{"ts": "2026-12-17T15:04:05Z", "temperature": 62.4, "vibration": 2.13, "current": 18.2}
```
