"""Database connection. SQLite on a laptop, PostgreSQL when DATABASE_URL is set."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def database_url() -> str:
    url = os.getenv("DATABASE_URL") or f"sqlite:///{(ROOT / 'backend' / 'aria.db').as_posix()}"
    # Hosts such as Neon give "postgresql://"; SQLAlchemy needs the driver name too.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def make_engine(url: str | None = None) -> Engine:
    # pool_pre_ping reconnects when the host has closed an idle connection.
    return create_engine(url or database_url(), pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
