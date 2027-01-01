"""The JIT is off on every connection UCM opens to PostgreSQL: on a large table it compiled one statement for
seconds. An operator's choice in the URL stays, and a server that refuses the setting is used as it is."""
import pytest
from psycopg.pq import TransactionStatus
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

import migration_runner
from models import db
from services import dashboard_aggregates
from tests import pg_app_harness
from utils import db_url
from utils.db_url import postgres_engine_options, sqlalchemy_url

on_postgresql = pytest.mark.skipif(not pg_app_harness.ENABLED, reason='UCM_TEST_APP_PG_URL not set')


def _url(options=''):
    url = pg_app_harness.APP_PG_URL
    return f"{url}{'&' if '?' in url else '?'}options={options}" if options else url


def _fresh(options=''):
    return create_engine(sqlalchemy_url(_url(options)), poolclass=NullPool)


def _status(connection):
    return connection.connection.driver_connection.info.transaction_status


@on_postgresql
def test_the_application_pool_works_without_jit(app):
    with app.app_context():
        db.session.remove()
        db.engine.dispose()
        assert db.session.execute(text('SHOW jit')).scalar() == 'off'
        db.session.rollback()
        assert db.session.execute(text('SHOW jit')).scalar() == 'off'
        db.session.remove()


@on_postgresql
@pytest.mark.parametrize('engine', [
    lambda: migration_runner._engine(_url()),
    lambda: create_engine(sqlalchemy_url(_url()), **postgres_engine_options(_url())),
    _fresh,
    lambda: _fresh('-c%20default_transaction_read_only%3Don'),
], ids=['migration runner', 'pool options', 'no pool', 'read only'])
def test_a_connection_is_handed_over_without_jit_nor_transaction(engine):
    engine = engine()
    try:
        with engine.connect() as connection:
            assert _status(connection) == TransactionStatus.IDLE
            assert connection.execute(text('SHOW jit')).scalar() == 'off'
    finally:
        engine.dispose()


@on_postgresql
def test_the_choice_written_in_the_url_stays():
    with _fresh('-c%20jit%3Don').connect() as connection:
        assert connection.execute(text('SHOW jit')).scalar() == 'on'
        connection.execute(text(db_url.JIT_OFF_IN_TRANSACTION))  # the work queue's own
        assert connection.execute(text('SHOW jit')).scalar() == 'on'


@on_postgresql
def test_a_refused_setting_leaves_a_connection_that_works(monkeypatch):
    monkeypatch.setattr(db_url, '_JIT_OFF', "SELECT set_config('no_such_setting', 'off', {})")
    with _fresh().connect() as connection:
        assert _status(connection) == TransactionStatus.IDLE
        assert connection.execute(text('SELECT 1')).scalar() == 1


@on_postgresql
def test_the_setting_of_one_transaction_ends_with_it_and_writes_nothing():
    """What the work queue runs: a read-only replica accepts it, and no warning is raised."""
    notices = []
    with _fresh('-c%20default_transaction_read_only%3Don').connect() as connection:
        connection.connection.driver_connection.add_notice_handler(lambda d: notices.append(d.message_primary))
        connection.execute(text('SET SESSION jit = on'))
        connection.commit()
        connection.execute(text(dashboard_aggregates.JIT_OFF_IN_TRANSACTION))
        assert connection.execute(text('SHOW jit')).scalar() == 'off'
        assert connection.execute(text('SELECT pg_current_xact_id_if_assigned()')).scalar() is None
        connection.commit()
        assert connection.execute(text('SHOW jit')).scalar() == 'on'
    assert notices == []


def test_another_database_is_asked_nothing():
    asked = []

    class Other:
        def cursor(self):
            asked.append('cursor')

        commit = rollback = cursor
    db_url._session_without_jit(Other(), None)
    assert asked == []
