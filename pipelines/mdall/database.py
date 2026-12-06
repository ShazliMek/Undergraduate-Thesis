import os
from urllib.parse import quote

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()


def normalize_database_url(value):
    scheme, separator, remainder = value.partition("://")
    authority, path_separator, path = remainder.partition("/")

    if authority.count("@") > 1:
        credentials, host = authority.rsplit("@", 1)
        username, credential_separator, password = credentials.partition(":")

        if credential_separator:
            authority = (
                f"{username}:{quote(password, safe='')}@{host}"
            )
            value = (
                f"{scheme}{separator}{authority}"
                f"{path_separator}{path}"
            )

    return value


DATABASE_URL = normalize_database_url(os.environ["DATABASE_URL"])

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False
)


class Base(DeclarativeBase):
    pass
