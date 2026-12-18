FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY monitor ./monitor
RUN pip install --no-cache-dir -e .
COPY alembic.ini ./
COPY migrations ./migrations
COPY panel ./panel
RUN useradd --no-create-home app
USER app
# Un solo proceso: el estado del detector vive en memoria.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn monitor.api:app --host 0.0.0.0 --port 8000"]
