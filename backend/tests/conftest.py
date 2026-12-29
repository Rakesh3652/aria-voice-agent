import os
import uuid

import pytest
from sqlalchemy import text

from aria.db import make_engine, make_session_factory
from aria.models import Base, Call
from aria.seed import reset_orders
from aria.tools import CallState


@pytest.fixture
def engine(tmp_path):
    """An empty database for each test: a SQLite file, or PostgreSQL if TEST_DATABASE_URL is set.

    A file, because an in-memory database shares one connection between threads, and
    transcript lines were lost when a tool ran at the same moment.
    """
    server_url = os.getenv("TEST_DATABASE_URL")
    if not server_url:
        engine = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
        Base.metadata.create_all(engine)
        yield engine
        engine.dispose()  # Windows cannot delete the file while it is open
        return
    server, schema = make_engine(server_url), f"test_{uuid.uuid4().hex}"
    with server.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    engine = make_engine(f"{server_url}?options=-csearch_path={schema}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()
    with server.begin() as connection:
        connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    server.dispose()


@pytest.fixture
def db(engine):
    with make_session_factory(engine)() as session:
        reset_orders(session)
        yield session


@pytest.fixture
def new_call(db):
    def start() -> CallState:
        call = Call()
        db.add(call)
        db.commit()
        return CallState(call_pk=call.id, user_turn=1)
    return start


@pytest.fixture
def state(new_call):
    return new_call()
