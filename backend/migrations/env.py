import os

from alembic import context
from dotenv import dotenv_values
from sqlalchemy import create_engine, pool

from app.config import ENV_FILE, normalize_database_url
from app.employees import Base
from app import workforce_models  # Register workforce tables with Base.metadata.

database_url = os.environ.get("DATABASE_URL") or dotenv_values(ENV_FILE).get("DATABASE_URL")
if not database_url:
    raise RuntimeError("Set DATABASE_URL in the environment or project .env file.")
database_url = normalize_database_url(database_url)

if context.is_offline_mode():
    context.configure(url=database_url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
