"""Read-only connections to the same PostgreSQL database as the pipelines."""
from contextlib import contextmanager
from functools import lru_cache
from sqlalchemy import create_engine, text


@lru_cache(maxsize=1)
def get_engine():
    # Lazy configuration lets health checks and docs work without a database.
    from pipelines.rds.sync import configured_engine
    return create_engine(configured_engine().url, pool_pre_ping=True,
                         connect_args={"connect_timeout": 5})


@contextmanager
def read_connection():
    with get_engine().connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        connection.execute(text("SET LOCAL statement_timeout = '20s'"))
        yield connection
