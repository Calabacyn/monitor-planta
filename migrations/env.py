from alembic import context
from sqlalchemy import create_engine

from monitor.config import config
from monitor.models import Base

url = context.config.get_main_option("sqlalchemy.url") or config.database_url

with create_engine(url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
