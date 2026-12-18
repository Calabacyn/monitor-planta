"""Las pruebas de integración usan PostgreSQL de verdad, en una base aparte que se crea y se borra."""

import os

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text

from monitor.api import create_app
from monitor.config import config

SERVER = make_url(os.getenv("TEST_DATABASE_URL", config.database_url))
TEST_DB = "monitor_test"


@pytest.fixture(scope="session")
def database_url():
    admin = create_engine(SERVER, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"drop database if exists {TEST_DB} with (force)"))
        c.execute(text(f"create database {TEST_DB}"))
    url = SERVER.set(database=TEST_DB).render_as_string(hide_password=False)
    alembic = AlembicConfig("alembic.ini")
    alembic.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic, "head")
    yield url
    with admin.connect() as c:
        c.execute(text(f"drop database {TEST_DB} with (force)"))


@pytest.fixture
def client(database_url):
    engine = create_engine(database_url)
    with engine.begin() as c:
        c.execute(text("truncate machine, reading, reading_minute, baseline, alarm restart identity cascade"))
    engine.dispose()
    with TestClient(create_app(database_url, with_mqtt=False)) as client:
        yield client
