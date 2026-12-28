"""Step 211: the validity dates a PostgreSQL outside UTC shifted come back to those of the certificate,
the wrong rows only, and what reads them (CRL, expiry webhooks) goes on from the right ones."""
import base64
import importlib
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, event, text

from models import db
from utils import certificate_dates
from utils.datetime_utils import utc_now

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
on_pg = [pytest.mark.postgres, pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')]
STEP = '211_dates_shifted_by_the_server_zone'
KEY = ec.generate_private_key(ec.SECP256R1())
NO_EXPIRY = datetime(9999, 12, 31, 23, 59, 59)
SUMMER, WINTER = datetime(2026, 7, 1, 10), datetime(2026, 1, 15, 10)
ZONES = ('Europe/Paris', 'America/New_York', 'Asia/Kolkata')
TABLES = {d.table: d for d in certificate_dates.CHECKED}


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _cert(start=WINTER, end=SUMMER, cn='step211.example.test'):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(KEY.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
            .sign(KEY, hashes.SHA256()))


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def _stored(table, pem):
    """The certificate as each table keeps it."""
    if table in ('certificates', 'certificate_authorities', 'ca_cross_certificates'):
        return base64.b64encode(pem).decode()
    return pem if table == 'auth_certificates' else pem.decode()


class Base:
    def __init__(self, engine, conn):
        self.engine, self.conn, self.postgres = engine, conn, engine.dialect.name == 'postgresql'

    def add(self, table, pem, start, end, zone=None, **values):
        """A row holding *start* and *end* as a server in *zone* stored them."""
        dates, unique = TABLES[table], uuid.uuid4().hex
        if table == 'ca_cross_certificates' and 'ca_id' not in values:
            values['ca_id'] = self.add('certificate_authorities', '', None, None)
        required = {
            'certificate_authorities': {'refid': unique, 'descr': 'step 211'},
            'certificates': {'refid': unique, 'descr': 'step 211'},
            'ca_cross_certificates': {'fingerprint_sha256': unique},
            'auth_certificates': {'user_id': 1, 'cert_serial': unique, 'cert_subject': 'CN=x', 'cert_issuer': unique},
            'trusted_certificates': {'name': 'step 211', 'fingerprint_sha256': unique},
            'discovered_certificates': {'target': unique},
        }[table]
        row = {**required, dates.start: start, dates.end: end,
               dates.certificate: _stored(table, pem) if isinstance(pem, bytes) else pem, **values}
        row_id = self.conn.execute(db.metadata.tables[table].insert().values(**row)).inserted_primary_key[0]
        if zone:
            self.shift(table, dates.start, row_id, zone)
            self.shift(table, dates.end, row_id, zone)
        return row_id

    def shift(self, table, column, row_id, zone):
        """What the server did: the instant, written on the clock of its zone."""
        if self.postgres:
            self.conn.execute(text(f"UPDATE {table} SET {column} = ({column} AT TIME ZONE 'UTC') AT TIME ZONE :z "
                                   "WHERE id = :i"), {'z': zone, 'i': row_id})
            return
        from datetime import timezone
        from zoneinfo import ZoneInfo
        at = db.metadata.tables[table].c[column]
        here = self.conn.execute(db.select(at).where(at.table.c.id == row_id)).scalar()
        there = here.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).replace(tzinfo=None)
        self.conn.execute(at.table.update().where(at.table.c.id == row_id).values({column: there}))

    def dates(self, table, row_id):
        d = db.metadata.tables[table].c
        return tuple(self.conn.execute(db.select(d[TABLES[table].start], d[TABLES[table].end])
                                       .where(d.id == row_id)).one())

    def value(self, sql, **params):
        return self.conn.execute(text(sql), params).scalar()


@contextmanager
def _database(kind):
    if kind == 'sqlite':
        engine = create_engine('sqlite://')
        db.metadata.create_all(engine)
        with engine.connect() as conn:
            yield Base(engine, conn)
        engine.dispose()
        return
    schema = f'step211_{uuid.uuid4().hex[:8]}'
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA {schema}'))
    engine = create_engine(f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{schema}")
    try:
        db.metadata.create_all(engine)
        with engine.connect() as conn:
            conn.execute(text("INSERT INTO users (id, username, email, password_hash, role) "
                              "VALUES (1, 'u', 'u@example.test', 'x', 'admin')"))
            yield Base(engine, conn)
            conn.rollback()
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        admin.dispose()


@pytest.fixture(params=['sqlite', pytest.param('postgresql', marks=on_pg)])
def base(app, request):
    with _database(request.param) as found:
        yield found


@pytest.fixture
def pg(app):
    with _database('postgresql') as found:
        yield found


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS[-1] == STEP or STEPS.index(STEP) == STEPS.index('210_certificate_most_specific_name') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


def test_sqlite_has_nothing_to_put_right():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    assert conn.total_changes == 0


@pytest.mark.parametrize('zone', ZONES)
@pytest.mark.parametrize('table', sorted(TABLES))
def test_the_dates_come_back_from_the_certificate(base, table, zone):
    spans = [(WINTER, SUMMER), (SUMMER, WINTER.replace(year=2027)), (WINTER, datetime(2051, 3, 1)),
             (datetime(2049, 12, 31, 23, 30), datetime(2050, 1, 1, 0, 30))]
    if base.postgres or zone == 'America/New_York':     # east, only PostgreSQL holds year 10000
        spans.append((WINTER, NO_EXPIRY))
    wrong = [(base.add(table, _pem(_cert(*span)), *span, zone=zone), span) for span in spans]
    right = [(base.add(table, _pem(_cert(*span)), *span), span) for span in spans]
    outcome = certificate_dates.correct(base.conn)
    assert outcome.corrected == {table: len(wrong)} and outcome.checked == len(wrong + right)
    for row_id, span in wrong + right:
        assert base.dates(table, row_id) == span
    assert not certificate_dates.correct(base.conn)


def test_only_the_wrong_rows_are_written_or_parsed(base, monkeypatch):
    for n in range(20):
        base.add('certificates', _pem(_cert(end=SUMMER + timedelta(hours=n))), WINTER, SUMMER + timedelta(hours=n))
    base.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Asia/Kolkata')
    # An issuer name that pushes the validity past the head read first is parsed whole, and kept
    long = _cert(cn='x' * 64)
    parsed, writes = [], []
    read = certificate_dates._certificate_dates
    monkeypatch.setattr(certificate_dates, '_certificate_dates', lambda blob: parsed.append(1) or read(blob))
    event.listen(base.engine, 'before_cursor_execute',
                 lambda _c, _cur, sql, params, _ctx, many: writes.append(len(params) if many else 1)
                 if sql.startswith('UPDATE certificates') and 'CASE' in sql else None)
    certificate_dates.correct(base.conn)
    assert len(parsed) == 1 and writes == [1]
    base.add('certificates', _pem(long), WINTER, SUMMER)
    monkeypatch.setattr(certificate_dates, '_HEAD', 200)
    assert not certificate_dates.correct(base.conn)


def test_an_unreadable_certificate_or_an_unknown_date_stops_nothing(base):
    broken = base64.b64encode(b'-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----').decode()
    kept = [base.add('certificates', crt, WINTER, SUMMER) for crt in ('not base64 !', broken, '', '\u00e9')]
    empty = base.add('certificates', _pem(_cert()), None, None)
    half = base.add('certificates', _pem(_cert()), None, SUMMER + timedelta(hours=1))
    pending = base.add('certificates', None, WINTER, SUMMER)
    shifted = base.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Asia/Kolkata')
    outcome = certificate_dates.correct(base.conn)
    assert outcome.corrected == {'certificates': 2} and outcome.unreadable == 3
    assert {base.dates('certificates', i) for i in (*kept, pending, shifted)} == {(WINTER, SUMMER)}
    assert base.dates('certificates', empty) == (None, None)
    assert base.dates('certificates', half) == (None, SUMMER)


def test_a_table_is_read_page_by_page(base, monkeypatch):
    monkeypatch.setattr(certificate_dates, 'BATCH', 3)
    pem = _pem(_cert())
    ids = [base.add('certificates', pem, WINTER, SUMMER, zone='Europe/Paris') for _ in range(10)]
    # The page size is read when the statement is built
    assert certificate_dates.correct(base.conn).corrected == {'certificates': 10}
    assert {base.dates('certificates', i) for i in ids} == {(WINTER, SUMMER)}


def test_a_row_renewed_between_the_read_and_the_write_keeps_its_dates(base, monkeypatch):
    row_id = base.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Asia/Kolkata')
    renewed = (SUMMER, datetime(2027, 7, 1))
    read = certificate_dates._certificate_dates

    def renew_meanwhile(blob):
        rows = db.metadata.tables['certificates']
        base.conn.execute(rows.update().where(rows.c.id == row_id).values(valid_from=renewed[0], valid_to=renewed[1]))
        return read(blob)
    monkeypatch.setattr(certificate_dates, '_certificate_dates', renew_meanwhile)
    certificate_dates.correct(base.conn)
    assert base.dates('certificates', row_id) == renewed


def _authority(base):
    refid = uuid.uuid4().hex
    base.add('certificate_authorities', _pem(_cert()), WINTER, SUMMER, refid=refid)
    return refid


def _record(base, caref, serial, valid_to):
    return base.conn.execute(db.metadata.tables['revoked_serials'].insert().values(
        caref=caref, serial_number=serial, valid_to=valid_to, revoked_at=WINTER)).inserted_primary_key[0]


def test_a_revocation_record_follows_its_certificate_only(base):
    caref = _authority(base)
    base.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='America/New_York', caref=caref, serial_number='17')
    held = _record(base, caref, '17', SUMMER - timedelta(hours=4))
    other = _record(base, caref, '18', SUMMER - timedelta(hours=4))    # its certificate is gone: nothing proves it
    fallback = _record(base, caref, '19', SUMMER + timedelta(days=200))
    base.add('certificates', _pem(_cert()), WINTER, SUMMER, caref=caref, serial_number='19')
    assert certificate_dates.correct(base.conn).corrected == {'certificates': 1, 'revoked_serials': 1}
    records = db.metadata.tables['revoked_serials']
    ends = dict(base.conn.execute(db.select(records.c.id, records.c.valid_to)).fetchall())
    assert ends == {held: SUMMER, other: SUMMER - timedelta(hours=4), fallback: SUMMER + timedelta(days=200)}


@pytest.mark.parametrize('holder, issuer', [('certificate_authorities', 'caref'), ('ca_cross_certificates', 'issuer_caref')])
def test_the_revocation_of_a_ca_follows_its_certificate_too(base, holder, issuer):
    """The CRL of its issuer names it until it expires: 3.13 left the record hours short."""
    caref = _authority(base)
    base.add(holder, _pem(_cert()), WINTER, SUMMER, zone='America/New_York', **{issuer: caref}, serial_number='21')
    # Its own dates already right, as 3.13 left them
    base.add(holder, _pem(_cert()), WINTER, SUMMER, **{issuer: caref}, serial_number='22')
    ids = [_record(base, caref, serial, SUMMER - timedelta(hours=4)) for serial in ('21', '22')]
    assert certificate_dates.correct(base.conn).corrected == {holder: 1, 'revoked_serials': 2}
    records = db.metadata.tables['revoked_serials']
    assert dict(base.conn.execute(db.select(records.c.id, records.c.valid_to)).fetchall()) == dict.fromkeys(ids, SUMMER)
    assert not certificate_dates.correct(base.conn)


@pytest.mark.parametrize('order', [1, -1])
def test_a_record_that_follows_one_of_two_certificates_stays(base, order):
    """A serial kept twice, with two ends: a second run writes nothing."""
    caref, later = _authority(base), SUMMER + timedelta(hours=2)
    for table, end in list(zip(('certificates', 'certificate_authorities'), (SUMMER, later)))[::order]:
        base.add(table, _pem(_cert(end=end)), WINTER, end, caref=caref, serial_number='23')
    kept = SUMMER if order == 1 else later
    record = _record(base, caref, '23', kept)
    assert not certificate_dates.correct(base.conn)
    records = db.metadata.tables['revoked_serials']
    assert base.conn.execute(db.select(records.c.valid_to).where(records.c.id == record)).scalar() == kept


@pytest.mark.parametrize('table, issuer', [('certificates', 'caref'), ('ca_cross_certificates', 'issuer_caref')])
@pytest.mark.parametrize('kept, recorded', [('255', 'ff'), ('ff', '255'), ('FF', '255')])
def test_a_serial_written_otherwise_is_the_same_certificate(base, table, issuer, kept, recorded):
    caref = _authority(base)
    base.add(table, _pem(_cert()), WINTER, SUMMER, **{issuer: caref}, serial_number=kept)
    record = _record(base, caref, recorded, SUMMER - timedelta(hours=4))
    assert certificate_dates.correct(base.conn).corrected == {'revoked_serials': 1}
    records = db.metadata.tables['revoked_serials']
    assert base.conn.execute(db.select(records.c.valid_to).where(records.c.id == record)).scalar() == SUMMER


def test_a_scep_refusal_moves_only_when_its_audit_entry_proves_it(base):
    requests, audits = db.metadata.tables['scep_requests'], db.metadata.tables['audit_logs']

    def refusal(decided, audited, status='rejected'):
        row_id = base.conn.execute(requests.insert().values(
            transaction_id=uuid.uuid4().hex, csr='x', status=status, approved_at=decided)).inserted_primary_key[0]
        if audited:
            base.conn.execute(audits.insert().values(
                timestamp=audited, action='scep_reject', resource_type='scep_request', resource_id=str(row_id)))
        return row_id
    at = SUMMER + timedelta(microseconds=1234)
    entry = at + timedelta(milliseconds=30)
    paris, kolkata = (refusal(at + timedelta(minutes=m), entry) for m in (120, 330))
    right, unproven = refusal(at, entry), refusal(at + timedelta(hours=2), None)
    odd = refusal(at + timedelta(minutes=37), entry)
    approved = refusal(at + timedelta(hours=2), entry, status='approved')
    # Another entry under the same id, hours away: its own one confirms the time
    base.conn.execute(audits.insert().values(timestamp=entry + timedelta(hours=2), action='scep_reject',
                                             resource_type='scep_request', resource_id=str(right)))
    assert certificate_dates.correct(base.conn).corrected == {'scep_requests': 2}
    kept = dict(base.conn.execute(db.select(requests.c.id, requests.c.approved_at)).fetchall())
    assert kept == {paris: at, kolkata: at, right: at, unproven: at + timedelta(hours=2),
                    odd: at + timedelta(minutes=37), approved: at + timedelta(hours=2)}
    assert not certificate_dates.correct(base.conn)


def test_scep_refusals_are_read_page_by_page(base, monkeypatch):
    monkeypatch.setattr(certificate_dates, 'BATCH', 3)
    requests, audits = db.metadata.tables['scep_requests'], db.metadata.tables['audit_logs']
    for n in range(10):
        row_id = base.conn.execute(requests.insert().values(
            transaction_id=f'page-{n}', csr='x', status='rejected',
            approved_at=SUMMER + timedelta(hours=2))).inserted_primary_key[0]
        base.conn.execute(audits.insert().values(timestamp=SUMMER, action='scep_reject',
                                                 resource_type='scep_request', resource_id=str(row_id)))
    assert certificate_dates.correct(base.conn).corrected == {'scep_requests': 10}
    assert set(base.conn.execute(db.select(requests.c.approved_at)).scalars()) == {SUMMER}


def test_the_expiry_mark_goes_back_before_a_certificate_nobody_announced(base):
    """East of UTC a certificate expired before its stored date, and the pass in between did not see it."""
    settings = db.metadata.tables['system_config']
    mark = SUMMER + timedelta(minutes=30)
    base.conn.execute(settings.insert().values(key=certificate_dates._MARK, value=mark.isoformat()))
    read = lambda: datetime.fromisoformat(base.value('SELECT value FROM system_config'))  # noqa: E731
    base.add('certificates', _pem(_cert(end=WINTER + timedelta(days=9))), WINTER, WINTER + timedelta(days=9),
             zone='Europe/Paris')    # announced long ago, late
    certificate_dates.correct(base.conn)
    assert read() == mark
    base.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Europe/Paris')
    certificate_dates.correct(base.conn)
    assert SUMMER - timedelta(minutes=1) < read() < SUMMER
    from services.notification.scheduler import EXPIRY_WEBHOOKS_MARK_KEY
    assert certificate_dates._MARK == EXPIRY_WEBHOOKS_MARK_KEY


def test_the_expiry_mark_stays_for_an_end_no_zone_explains(base):
    """A stored end a year late is put right, and announces nothing: no server zone made it."""
    mark = SUMMER + timedelta(minutes=30)
    base.conn.execute(db.metadata.tables['system_config'].insert().values(
        key=certificate_dates._MARK, value=mark.isoformat()))
    row_id = base.add('certificates', _pem(_cert()), WINTER, SUMMER + timedelta(days=365))
    assert certificate_dates.correct(base.conn).corrected == {'certificates': 1}
    assert base.dates('certificates', row_id) == (WINTER, SUMMER)
    assert base.value('SELECT value FROM system_config') == mark.isoformat()


# --- PostgreSQL only: the step, dates Python cannot read, the runner, a rolling update -------

def _marked(test):
    for mark in on_pg:
        test = mark(test)
    return test


@_marked
def test_dates_past_year_9999_are_readable_again_even_with_an_unreadable_certificate(pg):
    good = pg.add('certificate_authorities', _pem(_cert(end=NO_EXPIRY)), WINTER, NO_EXPIRY, zone='Europe/Paris')
    bad = pg.add('certificate_authorities', 'broken', WINTER, NO_EXPIRY, zone='Europe/Paris')
    caref = _authority(pg)
    record = _record(pg, caref, '17', NO_EXPIRY)
    pg.shift('revoked_serials', 'valid_to', record, 'Asia/Kolkata')
    with pytest.raises(Exception, match='year 10K'):
        pg.dates('certificate_authorities', bad)
    _step().upgrade(pg.conn)
    assert pg.dates('certificate_authorities', good) == (WINTER, NO_EXPIRY)
    assert pg.dates('certificate_authorities', bad)[1] == NO_EXPIRY
    records = db.metadata.tables['revoked_serials']
    assert pg.conn.execute(db.select(records.c.valid_to)).scalar() == NO_EXPIRY


@_marked
@pytest.mark.parametrize('now', ['UTC', 'Pacific/Auckland'])
def test_the_zone_of_the_session_that_upgrades_changes_nothing(pg, now, capsys):
    """A server put to UTC since keeps the rows it shifted, and one still elsewhere shifts none again."""
    pg.conn.execute(text(f"SET TIME ZONE '{now}'"))
    ids = [pg.add('certificates', _pem(_cert()), WINTER, SUMMER, zone=z) for z in (None, *ZONES)]
    _step().upgrade(pg.conn)
    assert {pg.dates('certificates', i) for i in ids} == {(WINTER, SUMMER)}
    assert 'corrected: certificates 3' in capsys.readouterr().out
    _step().upgrade(pg.conn)
    assert 'none to correct' in capsys.readouterr().out


@_marked
def test_a_database_3_13_went_through_gets_its_ca_revocations_right(pg):
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    last = '212_ca_revocations_shifted_by_the_server_zone'
    assert last in STEPS
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != last)}) == [last]
    caref = _authority(pg)
    pg.add('certificate_authorities', _pem(_cert()), WINTER, SUMMER, caref=caref, serial_number='23')
    record = _record(pg, caref, '23', SUMMER - timedelta(hours=4))
    importlib.import_module(f'migrations._from_2_254.{last}').upgrade(pg.conn)
    records = db.metadata.tables['revoked_serials']
    assert pg.conn.execute(db.select(records.c.valid_to).where(records.c.id == record)).scalar() == SUMMER


@_marked
def test_a_start_cut_in_the_middle_begins_again(pg, monkeypatch):
    """The runner commits the step with its registry row: a cut leaves the dates and no row."""
    import migration_runner
    from migrations._from_2_254 import recorded
    monkeypatch.setattr(certificate_dates, 'BATCH', 2)
    ids = [pg.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Europe/Paris') for _ in range(5)]
    migration_runner._ensure_tracking_table(pg.engine, True)
    pg.conn.commit()
    shifted = [pg.dates('certificates', i) for i in ids]
    pg.conn.commit()
    with monkeypatch.context() as patch:
        def cut(*_):
            raise RuntimeError('cut')
        patch.setattr(certificate_dates, '_revocation_records', cut)
        assert migration_runner._run_step(pg.engine, True, None, STEP, record=True) is False
    assert [pg.dates('certificates', i) for i in ids] == shifted
    assert pg.value('SELECT count(*) FROM _migrations') == 0
    pg.conn.commit()
    assert migration_runner._run_step(pg.engine, True, None, STEP, record=True) is True
    assert {pg.dates('certificates', i) for i in ids} == {(WINTER, SUMMER)}
    assert pg.value('SELECT name FROM _migrations') == recorded(STEP)


@_marked
def test_a_rolling_update_compares_again_once_the_former_nodes_are_gone(app, pg, monkeypatch):
    from config.settings import Config
    from types import SimpleNamespace
    import models
    monkeypatch.setattr(Config, 'HA_MODE', True)
    nodes = db.metadata.tables['cluster_nodes']
    pg.conn.execute(nodes.insert().values(node_id='old', version='3.12', pid=1, started_at=utc_now(),
                                          heartbeat_at=utc_now(), is_leader=False))
    _step().upgrade(pg.conn)
    late = pg.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Europe/Paris')    # by the old node, since
    pg.conn.commit()
    monkeypatch.setattr(models, 'db', SimpleNamespace(engine=pg.engine))
    recheck = certificate_dates.recheck_after_rolling_update
    assert recheck()['status'] == 'waiting'
    pg.conn.execute(nodes.update().values(pid=None))
    pg.conn.commit()
    assert recheck() == {'status': 'done', 'corrected': {'certificates': 1}}
    assert recheck() == {'status': 'current'}
    assert pg.dates('certificates', late) == (WINTER, SUMMER)
    pg.conn.commit()
    # Every node already on this version: nothing is left to compare again
    _step().upgrade(pg.conn)
    assert pg.value('SELECT count(*) FROM system_config') == 0


def test_the_recheck_stays_on_the_database_it_describes():
    from services.backup.installation import is_local_setting
    assert is_local_setting(certificate_dates.RECHECK_KEY)
