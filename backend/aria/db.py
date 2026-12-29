"""Database connection. SQLite on a laptop, PostgreSQL when DATABASE_URL is set."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _with_driver(url: str) -> str:
    # Hosts such as Supabase give "postgresql://"; SQLAlchemy needs the driver name too.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def make_engine(url: str | None = None) -> Engine:
    # pool_pre_ping reconnects when the host has closed an idle connection.
    url = url or os.getenv("DATABASE_URL") or f"sqlite:///{(ROOT / 'backend' / 'aria.db').as_posix()}"
    url = _with_driver(url)
    # Supabase shares its connections between many clients, so a statement prepared on one
    # may be missing on the next. None turns prepared statements off.
    options = {"prepare_threshold": None, "connect_timeout": 5} if url.startswith("postgresql") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=options)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
