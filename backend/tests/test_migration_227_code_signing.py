"""Step 227 (#537): the three tables of code signing. Both backends; a second run keeps what was written since."""
import importlib
import os

import pytest
from sqlalchemy import create_engine, inspect, text

from models.code_signing import CodeSignature, CodeSigningProfile, CodeSigningProfileKey

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
NAME = '227_code_signing'
TABLES = [m.__table__ for m in (CodeSigningProfile, CodeSigningProfileKey, CodeSignature)]
STEP = importlib.import_module(f'migrations._from_2_254.{NAME}')


def _upgrade_twice(conn, target):
    STEP.upgrade(target)
    conn.execute(TABLES[0].insert().values(
        refid='kept', name='kept', certificate_refid='r', digest_algorithms='[]', file_types='[]', timestamp=True,
        hourly_quota=60, enabled=True))
    STEP.upgrade(target)
    assert conn.execute(text('SELECT name FROM code_signing_profiles')).all() == [('kept',)]


def _check(conn, **where):
    seen = inspect(conn)
    for table in TABLES:
        columns = {c['name']: (c['nullable'], getattr(c['type'], 'length', None))
                   for c in seen.get_columns(table.name, **where) if c['name'] != 'id'}
        assert columns == {c.name: (c.nullable, getattr(c.type, 'length', None))
                           for c in table.columns if c.name != 'id'}, table.name
        made = {(i['name'], tuple(i['column_names'])) for i in seen.get_indexes(table.name, **where)
                if not i.get('duplicates_constraint')}
        assert made == {(i.name, tuple(c.name for c in i.columns)) for i in table.indexes}
        assert {tuple(u['column_names']) for u in seen.get_unique_constraints(table.name, **where)} == {
            (c.name,) for c in table.columns if c.unique}
    assert [(k['referred_table'], k['options'].get('ondelete')) for table in TABLES
            for k in seen.get_foreign_keys(table.name, **where)] == [('code_signing_profiles', 'CASCADE')]


def test_it_is_the_last_step_of_this_branch():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(NAME) > STEPS.index('225_acme_order_sent_csr')


def test_sqlite():
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        _upgrade_twice(conn, conn.connection.driver_connection)
        _check(conn)
        # The number of a deleted profile or signature, which the audit names, is not given again
        conn.execute(text('DELETE FROM code_signing_profiles'))
        conn.execute(text("INSERT INTO code_signing_profiles (refid, name, certificate_refid, digest_algorithms, "
                          "file_types, timestamp, hourly_quota, enabled) VALUES ('next', 'next', 'r', '[]', '[]', 1, 60, 1)"))
        assert conn.execute(text('SELECT id FROM code_signing_profiles')).scalar() == 2
    engine.dispose()


@pytest.mark.postgres
@pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')
def test_postgres():
    from tests.conftest import pg_bench_exclusive
    schema = f"migtest_227_{os.getenv('PYTEST_XDIST_WORKER', 'main')}"
    engine = create_engine(PG_URL)
    with pg_bench_exclusive():
        conn = engine.connect()
        try:
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.execute(text(f'CREATE SCHEMA {schema}'))
            conn.execute(text(f'SET search_path TO {schema}'))
            _upgrade_twice(conn, conn)
            _check(conn, schema=schema)
        finally:
            conn.rollback()
            conn.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
            conn.commit()
            conn.close()
            engine.dispose()
