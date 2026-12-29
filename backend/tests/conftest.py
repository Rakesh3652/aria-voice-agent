import pytest
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from aria.db import make_session_factory
from aria.models import Base, Call
from aria.seed import reset_orders
from aria.tools import CallState


@pytest.fixture
def db():
    # A fresh in-memory database for every test, so tests never touch real data.
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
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
