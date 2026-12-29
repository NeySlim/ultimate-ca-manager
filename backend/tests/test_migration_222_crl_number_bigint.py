"""Step 222: a CRL number is a BIGINT (a PostgreSQL integer ends at 2**31 - 1, some CAs number their CRLs
by date and time). Once only, rows and indexes kept, and a node of the release before goes on."""
import importlib

import pytest
from sqlalchemy import BigInteger, Column, Integer, MetaData, Table, create_engine, event, func, select, text
from sqlalchemy.exc import DBAPIError

from models.crl import CRLMetadata, CRLNumberCounter
from tests.upgrade_2254_support import BACKENDS, differences, fresh_metadata, make_base, snapshot

STEP = '222_crl_number_bigint'
LAST_OF_3_13 = '211_dates_shifted_by_the_server_zone'
CRLS, COUNTERS = CRLMetadata.__tablename__, CRLNumberCounter.__tablename__
COLUMNS = {(CRLS, 'crl_number'), (CRLS, 'base_crl_number'), (COUNTERS, 'last_number')}
DATED = 20261229101500


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


@pytest.fixture(params=BACKENDS)
def base(request, tmp_path, monkeypatch):
    yield from make_base(request.param, tmp_path, monkeypatch, 'crlnum')


def _rows(db):
    """A CA with a complete CRL and its delta, and the counter of its issuer."""
    db.run("INSERT INTO certificate_authorities (id, refid, descr, crt) VALUES (7, 'r7', 'Root', 'x')")
    for number, is_delta, of in ((41, 'FALSE', None), (42, 'TRUE', 41)):
        db.run(f"INSERT INTO {CRLS} (ca_id, crl_number, this_update, next_update, crl_pem, crl_der, is_delta, base_crl_number) "
               f"VALUES (7, :n, '2026-12-01 00:00:00', '2026-12-08 00:00:00', 'pem', :der, {is_delta}, :base)",
               {'n': number, 'der': b'der', 'base': of})
    db.run(f"INSERT INTO {COUNTERS} (issuer_key, last_number) VALUES ('k', 42)")


def _kept(db):
    return (db.run(f'SELECT ca_id, crl_number, base_crl_number, crl_pem FROM {CRLS} ORDER BY crl_number'),
            db.run(f'SELECT issuer_key, last_number FROM {COUNTERS}'))


KEPT = [(7, 41, None, 'pem'), (7, 42, 41, 'pem')], [('k', 42)]


def _types(db):
    return {(t, c): kind for t, c, kind in db.run(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        f"WHERE table_schema = current_schema() AND table_name IN ('{CRLS}', '{COUNTERS}')") if (t, c) in COLUMNS}


def _files(db):
    """Where PostgreSQL stores each table: another file once the table is rewritten."""
    return db.run(f"SELECT relname, relfilenode FROM pg_class WHERE oid IN ('{CRLS}'::regclass, '{COUNTERS}'::regclass) ORDER BY 1")


def _checked(db):
    """The upgraded database keeps its rows, its uniqueness, and takes a dated number."""
    assert _kept(db) == KEPT
    indexes = {name: made for (kind, _, name), made in snapshot(db.engine).items() if kind == 'index'}
    assert indexes['uix_crl_ca_number'].startswith('unique ') and '(ca_id, crl_number)' in indexes['uix_crl_ca_number']
    if db.dialect == 'postgresql':
        assert _types(db) == dict.fromkeys(COLUMNS, 'bigint')
    db.run(f'UPDATE {CRLS} SET crl_number = :n WHERE crl_number = 42', {'n': DATED})
    db.run(f'UPDATE {COUNTERS} SET last_number = :n', {'n': DATED})
    assert _kept(db) == ([(7, 41, None, 'pem'), (7, DATED, 41, 'pem')], [('k', DATED)])


def _as_fresh(db, tmp_path, monkeypatch):
    """No difference with a fresh install in the two tables; on SQLite an INTEGER holds 64 bits as it is."""
    for fresh in make_base(db.dialect, tmp_path, monkeypatch, 'crlnumfresh', sql=''):
        fresh_metadata().create_all(fresh.engine)
        found = [d for d in differences(snapshot(db.engine), snapshot(fresh.engine)) if d[1] in (CRLS, COUNTERS)]
    if db.dialect == 'sqlite':
        found = [d for d in found if d[0] != 'column' or (d[3][0], d[4][0]) != ('INTEGER', 'BIGINT')]
        found = [d for d in found if d[0] != 'column' or d[3][1:] != d[4][1:]]
    assert found == []


def _up_to(monkeypatch, last):
    """The upgrade steps end at *last*, as in the release that had it last."""
    import migrations._from_2_254 as steps
    every = steps.STEPS
    monkeypatch.setattr(steps, 'STEPS', every[:every.index(last) + 1])
    return lambda: monkeypatch.setattr(steps, 'STEPS', every)


def test_the_step_is_the_last_and_the_models_follow():
    from migrations._from_2_254 import STEPS
    assert STEPS.index(STEP) == STEPS.index('221_kept_revocations') + 1
    for model in (CRLMetadata, CRLNumberCounter):
        for table, column in COLUMNS:
            if table == model.__tablename__:
                assert isinstance(model.__table__.columns[column].type, BigInteger), column


def test_a_2_254_database_is_upgraded(base, tmp_path, monkeypatch):
    _rows(base)
    assert base.upgrade()
    _as_fresh(base, tmp_path, monkeypatch)
    _checked(base)


def test_a_3_13_database_is_upgraded_at_its_next_start(base, tmp_path, monkeypatch):
    every_step = _up_to(monkeypatch, LAST_OF_3_13)
    _rows(base)
    assert base.upgrade()
    if base.dialect == 'postgresql':
        assert _types(base) == dict.fromkeys(COLUMNS, 'integer')
    every_step()
    assert base.upgrade()
    assert f'300_upgrade_from_2_254/{STEP}' in base.registry()
    _as_fresh(base, tmp_path, monkeypatch)
    _checked(base)


def _run_step(db):
    """The step run once; the ALTER statements it sent."""
    sent = []
    event.listen(db.engine, 'before_cursor_execute', lambda conn, cursor, statement, *a: sent.append(statement))
    connection = db.connection()
    if db.dialect == 'sqlite':
        _step().upgrade(connection)
        connection.close()
        return []
    with connection as conn:
        _step().upgrade(conn)
    return [statement for statement in sent if statement.startswith('ALTER')]


def test_a_second_run_changes_nothing(base):
    _rows(base)
    if base.dialect == 'postgresql':
        # One column widened already: only the others change
        base.run(f'ALTER TABLE {CRLS} ALTER COLUMN base_crl_number TYPE BIGINT')
    assert _run_step(base) == ([f'ALTER TABLE {CRLS} ALTER COLUMN crl_number TYPE BIGINT',
                                f'ALTER TABLE {COUNTERS} ALTER COLUMN last_number TYPE BIGINT']
                               if base.dialect == 'postgresql' else [])
    before = snapshot(base.engine), _files(base) if base.dialect == 'postgresql' else None
    assert _run_step(base) == []
    assert (snapshot(base.engine), _files(base) if base.dialect == 'postgresql' else None) == before
    _checked(base)


@pytest.mark.parametrize('dialect', BACKENDS)
def test_a_database_without_the_tables_is_left_alone(dialect, tmp_path, monkeypatch):
    for db in make_base(dialect, tmp_path, monkeypatch, 'crlnumnone', sql=''):
        _run_step(db)
        assert db.tables() == set()


@pytest.fixture
def running_node(tmp_path, monkeypatch):
    """A PostgreSQL database before the step, and a node of the release before connected to it:
    its columns are Integer, its driver prepares what it runs often on the server."""
    for db in make_base('postgresql', tmp_path, monkeypatch, 'crlnumnode'):
        _rows(db)
        from utils.db_url import postgres_engine_options, sqlalchemy_url
        url = sqlalchemy_url(db.url)
        options = postgres_engine_options(url, environ={})
        options['connect_args']['options'] = db.options
        engine = create_engine(url, pool_size=1, max_overflow=0, **options)
        meta = MetaData()
        crls = Table(CRLS, meta, Column('id', Integer, primary_key=True), Column('ca_id', Integer),
                     Column('crl_number', Integer))
        counters = Table(COUNTERS, meta, Column('id', Integer, primary_key=True), Column('last_number', Integer))
        try:
            yield db, engine, crls, counters
        finally:
            engine.dispose()


@pytest.mark.postgres
@pytest.mark.parametrize('ends,refused', [('rollback', 0), ('commit', 1)])
def test_a_node_of_the_release_before_reads_and_writes_the_wider_columns(running_node, ends, refused):
    """A rollback, which ends every read-only request, drops what the driver prepared. On a connection
    that only ever committed, the first read after the step fails once, then runs."""
    db, engine, crls, counters = running_node
    newest = select(crls.c.id, crls.c.crl_number).where(crls.c.ca_id == 7).order_by(crls.c.crl_number.desc()).limit(1)

    def read():
        with engine.connect() as conn:
            found = conn.execute(newest).one().crl_number, conn.execute(select(func.max(crls.c.crl_number))).scalar()
            getattr(conn, ends)()
            return found

    def publish(number):
        with engine.begin() as conn:
            conn.execute(counters.update().values(last_number=number))
            conn.execute(crls.update().where(crls.c.crl_number == number - 1).values(crl_number=number))

    for number in range(43, 51):
        publish(number)
        assert read() == (number, number)
    with engine.connect() as conn:
        prepared = conn.execute(text("SELECT count(*) FROM pg_prepared_statements WHERE statement LIKE 'SELECT%crl_number%'")).scalar()
        conn.commit()
    assert bool(prepared) == (ends == 'commit')

    _run_step(db)

    failed = []
    for _ in range(4):
        try:
            assert read() == (50, 50)
        except DBAPIError as exc:
            failed.append(str(exc.orig))
    assert len(failed) == refused and all('cached plan must not change result type' in f for f in failed)
    for number in range(51, 60):
        publish(number)
    assert read() == (59, 59)

    # A dated CRL uploaded meanwhile on an upgraded node is read; numbering above it waits for the upgrade
    db.run(f'UPDATE {CRLS} SET crl_number = :n WHERE crl_number = 59', {'n': DATED})
    assert read() == (DATED, DATED)
    with pytest.raises(DBAPIError, match='NumericValueOutOfRange'):
        publish(DATED + 1)
    assert read() == (DATED, DATED)
