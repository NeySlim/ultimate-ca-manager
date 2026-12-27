"""The validity dates a PostgreSQL outside UTC shifted come back to those of the certificate, the wrong rows
only: once at start, and in what a restore or a switch of database brings back."""
import base64
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import create_engine, event, text

from models import CA, db
from utils import certificate_dates
from utils.datetime_utils import utc_now

PG_URL = os.getenv('UCM_TEST_PG_URL') or os.getenv('UCM_TEST_APP_PG_URL')
on_pg = [pytest.mark.postgres, pytest.mark.skipif(not PG_URL, reason='no PostgreSQL URL set')]
KEY = ec.generate_private_key(ec.SECP256R1())
NO_EXPIRY = datetime(9999, 12, 31, 23, 59, 59)
SUMMER, WINTER = datetime(2026, 7, 1, 10), datetime(2026, 1, 15, 10)
ZONES = ('Europe/Paris', 'America/New_York', 'Asia/Kolkata')
TABLES = {d.table: d for d in certificate_dates.CHECKED}


def _cert(start=WINTER, end=SUMMER, cn='dates.example.test'):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(KEY.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end)
            .sign(KEY, hashes.SHA256()))


def _ssh(start, end, principals=1):
    """The OpenSSH certificate of the span; *end* None for one that never ends."""
    from cryptography.hazmat.primitives.serialization import ssh
    at = [2 ** 64 - 1 if d is None else int(d.replace(tzinfo=timezone.utc).timestamp()) for d in (start, end)]
    return (ssh.SSHCertificateBuilder().public_key(KEY.public_key()).serial(1).key_id(b'dates')
            .type(ssh.SSHCertificateType.USER).valid_principals([b'principal-%04d' % n for n in range(principals)])
            .valid_after(at[0]).valid_before(at[1]).sign(KEY).public_bytes().decode())


def _certified(table, span):
    return _ssh(*span) if table == 'ssh_certificates' else _pem(_cert(*span))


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
        self._ssh_ca = None

    def ssh_ca(self):
        if self._ssh_ca is None:
            self._ssh_ca = self.conn.execute(db.metadata.tables['ssh_cas'].insert().values(
                refid=uuid.uuid4().hex, descr='dates', ca_type='user', public_key='x', private_key='x', fingerprint=uuid.uuid4().hex,
                key_type='ed25519')).inserted_primary_key[0]
        return self._ssh_ca

    def add(self, table, pem, start, end, zone=None, **values):
        """A row holding *start* and *end* as a server in *zone* stored them."""
        dates, unique = TABLES[table], uuid.uuid4().hex
        if table == 'ca_cross_certificates' and 'ca_id' not in values:
            values['ca_id'] = self.add('certificate_authorities', '', None, None)
        required = {
            'certificate_authorities': {'refid': unique, 'descr': 'dates'},
            'certificates': {'refid': unique, 'descr': 'dates'},
            'ca_cross_certificates': {'fingerprint_sha256': unique},
            'auth_certificates': {'user_id': 1, 'cert_serial': unique, 'cert_subject': 'CN=x', 'cert_issuer': unique},
            'trusted_certificates': {'name': 'dates', 'fingerprint_sha256': unique},
            'discovered_certificates': {'target': unique},
            'ssh_certificates': {'refid': unique, 'cert_type': 'user', 'key_id': 'dates', 'public_key': 'x', 'serial': 1,
                                 'principals': '[]', 'key_type': 'ed25519', 'fingerprint': 'x'},
        }[table]
        if table == 'ssh_certificates':
            required['ssh_ca_id'] = self.ssh_ca()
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
    schema = f'dates_{uuid.uuid4().hex[:8]}'
    admin = create_engine(PG_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA {schema}'))
    engine = create_engine(f"{PG_URL}{'&' if '?' in PG_URL else '?'}options=-csearch_path%3D{schema}")
    try:
        db.metadata.create_all(engine)
        with engine.connect() as conn:
            conn.execute(db.metadata.tables['users'].insert().values(
                id=1, username='u', email='u@example.test', password_hash='x', role='admin'))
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


@pytest.mark.parametrize('zone', ZONES)
@pytest.mark.parametrize('table', sorted(TABLES))
def test_the_dates_come_back_from_the_certificate(base, table, zone):
    spans = [(WINTER, SUMMER), (SUMMER, WINTER.replace(year=2027)), (WINTER, datetime(2051, 3, 1)),
             (datetime(2049, 12, 31, 23, 30), datetime(2050, 1, 1, 0, 30))]
    if base.postgres or zone == 'America/New_York':     # east, only PostgreSQL holds year 10000
        spans.append((WINTER, NO_EXPIRY))
    wrong = [(base.add(table, _certified(table, span), *span, zone=zone), span) for span in spans]
    right = [(base.add(table, _certified(table, span), *span), span) for span in spans]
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
    assert not certificate_dates.correct(base.conn).corrected    # what was not written is not counted
    assert base.dates('certificates', row_id) == renewed


@pytest.mark.parametrize('begin', ['-----BEGIN CERTIFICATE-----\nFriendly-Name: dates\n\n', '-----BEGIN X509 CERTIFICATE-----\n'])
def test_a_certificate_the_product_reads_is_read(base, begin):
    """RFC 1421 headers, and the former label, are read by the loader UCM uses everywhere."""
    pem = _pem(_cert()).decode().replace('-----BEGIN CERTIFICATE-----\n', begin)
    if 'X509' in begin:
        pem = pem.replace('END CERTIFICATE', 'END X509 CERTIFICATE')
    row_id = base.add('certificates', pem.encode(), WINTER, SUMMER, zone='America/New_York')
    outcome = certificate_dates.correct(base.conn)
    assert outcome.corrected == {'certificates': 1} and outcome.unreadable == 0
    assert base.dates('certificates', row_id) == (WINTER, SUMMER)


def test_ssh_certificates_without_an_end_or_that_do_not_read_are_left(base):
    kept = [base.add('ssh_certificates', text_, WINTER, SUMMER)
            for text_ in (_ssh(WINTER, None), 'not a certificate', _ssh(WINTER, SUMMER).split()[0])]
    # One whose principals push its validity past the head read first is parsed whole
    long = base.add('ssh_certificates', _ssh(WINTER, SUMMER, principals=200), WINTER, SUMMER, zone='America/New_York')
    outcome = certificate_dates.correct(base.conn)
    assert outcome.corrected == {'ssh_certificates': 1} and outcome.unreadable == 3
    assert {base.dates('ssh_certificates', i) for i in (*kept, long)} == {(WINTER, SUMMER)}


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
    """The CRL of its issuer names it until it expires: the record stayed hours short."""
    caref = _authority(base)
    base.add(holder, _pem(_cert()), WINTER, SUMMER, zone='America/New_York', **{issuer: caref}, serial_number='21')
    # Its own dates already right
    base.add(holder, _pem(_cert()), WINTER, SUMMER, **{issuer: caref}, serial_number='22')
    ids = [_record(base, caref, serial, SUMMER - timedelta(hours=4)) for serial in ('21', '22')]
    assert certificate_dates.correct(base.conn).corrected == {holder: 1, 'revoked_serials': 2}
    records = db.metadata.tables['revoked_serials']
    assert dict(base.conn.execute(db.select(records.c.id, records.c.valid_to)).fetchall()) == dict.fromkeys(ids, SUMMER)
    assert not certificate_dates.correct(base.conn)


@pytest.mark.parametrize('kept, recorded', [('255', 'ff'), ('ff', '255'), ('FF', 'ff')])
def test_a_serial_written_otherwise_is_the_same_certificate(base, kept, recorded):
    caref = _authority(base)
    base.add('certificates', _pem(_cert()), WINTER, SUMMER, caref=caref, serial_number=kept)
    record = _record(base, caref, recorded, SUMMER - timedelta(hours=4))
    assert certificate_dates.correct(base.conn).corrected == {'revoked_serials': 1}
    assert base.conn.execute(db.select(db.metadata.tables['revoked_serials'].c.valid_to).where(
        db.metadata.tables['revoked_serials'].c.id == record)).scalar() == SUMMER


# --- PostgreSQL only: dates Python cannot read, the pass of a start -------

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
    certificate_dates.correct(pg.conn)
    assert pg.dates('certificate_authorities', good) == (WINTER, NO_EXPIRY)
    assert pg.dates('certificate_authorities', bad)[1] == NO_EXPIRY
    records = db.metadata.tables['revoked_serials']
    assert pg.conn.execute(db.select(records.c.valid_to)).scalar() == NO_EXPIRY


@_marked
@pytest.mark.parametrize('now', ['UTC', 'Pacific/Auckland'])
def test_a_start_corrects_once_and_only_once(pg, now, monkeypatch):
    """A server put to UTC since keeps the rows it shifted, and one still elsewhere shifts none again."""
    listener = event.listens_for(pg.engine, 'connect')(
        lambda dbapi, _record: (dbapi.execute(f"SET TIME ZONE '{now}'"), dbapi.commit()))
    ids = [pg.add('certificates', _pem(_cert()), WINTER, SUMMER, zone=z) for z in (None, *ZONES)]
    pg.conn.commit()
    pg.engine.pool.dispose()
    assert certificate_dates.correct_once(pg.engine).corrected == {'certificates': 3}
    assert {pg.dates('certificates', i) for i in ids} == {(WINTER, SUMMER)}
    pg.conn.commit()
    monkeypatch.setattr(certificate_dates, 'correct', lambda _conn: pytest.fail('compared again'))
    assert certificate_dates.correct_once(pg.engine) is None
    event.remove(pg.engine, 'connect', listener)


@_marked
def test_a_start_keeps_longer_the_records_no_certificate_dates(pg):
    """RFC 5280 s3.3: kept 12 hours too long is harmless, gone hours early is not. Once, at the start only."""
    caref, early = _authority(pg), SUMMER - timedelta(hours=4)
    pg.add('certificates', _pem(_cert()), WINTER, SUMMER, caref=caref, serial_number='held')
    pg.add('certificates', 'broken', WINTER, early, caref=caref, serial_number='broken')
    pg.add('certificates', None, WINTER, early, caref=caref, serial_number='pending')
    pg.add('certificate_authorities', _pem(_cert()), WINTER, SUMMER, caref=caref, serial_number='child')
    pg.conn.execute(db.metadata.tables['ca_cross_certificates'].insert().values(
        ca_id=pg.value('SELECT min(id) FROM certificate_authorities'), crt='x', issuer_caref=caref, serial_number='cross',
        subject='CN=x', issuer='CN=y', fingerprint_sha256=uuid.uuid4().hex))
    said = {'held': SUMMER, 'child': SUMMER, 'cross': SUMMER, 'no end': NO_EXPIRY, 'gone': early, 'broken': early,
            'pending': early, 'nearly no end': NO_EXPIRY - timedelta(hours=5)}
    for serial, end in said.items():
        _record(pg, caref, serial, end)
    records = db.metadata.tables['revoked_serials']

    def ends():
        return dict(pg.conn.execute(db.select(records.c.serial_number, records.c.valid_to)).fetchall())
    assert not certificate_dates.correct(pg.conn)    # what a restore or a switch runs prolongs none
    assert ends() == said
    pg.conn.commit()
    outcome = certificate_dates.correct_once(pg.engine)
    assert outcome.prolonged == 4 and '4 revocation record(s)' in outcome.describe()
    longer = early + timedelta(hours=12)
    after = {**said, 'gone': longer, 'broken': longer, 'pending': longer, 'nearly no end': NO_EXPIRY}
    assert ends() == after
    pg.conn.commit()
    assert certificate_dates.correct_once(pg.engine) is None and ends() == after


@_marked
def test_a_start_cut_in_the_middle_begins_again(pg, monkeypatch):
    monkeypatch.setattr(certificate_dates, 'BATCH', 2)
    ids = [pg.add('certificates', _pem(_cert()), WINTER, SUMMER, zone='Europe/Paris') for _ in range(5)]
    pg.conn.commit()
    shifted = [pg.dates('certificates', i) for i in ids]
    pg.conn.commit()
    with monkeypatch.context() as patch:
        def cut(*_):
            raise RuntimeError('cut')
        patch.setattr(certificate_dates, '_revocation_records', cut)
        with pytest.raises(RuntimeError, match='cut'):
            certificate_dates.correct_once(pg.engine)
    assert [pg.dates('certificates', i) for i in ids] == shifted
    assert pg.value('SELECT count(*) FROM system_config') == 0
    pg.conn.commit()
    assert certificate_dates.correct_once(pg.engine).corrected == {'certificates': 5}
    assert {pg.dates('certificates', i) for i in ids} == {(WINTER, SUMMER)}


def test_sqlite_never_shifted_a_date():
    engine = create_engine('sqlite://')
    assert certificate_dates.correct_once(engine) is None


def test_the_setting_stays_on_the_database_it_describes():
    from services.backup.installation import LOCAL_SETTINGS
    assert certificate_dates.DONE_KEY in LOCAL_SETTINGS


# --- what brings rows back --------------------------------------------------------------------

def _shift_here(ca_id):
    """The dates of a CA of the application, as a server in New York stored them, once those
    other test files left wrong are right."""
    certificate_dates.correct(db.session.connection())
    db.session.commit()
    ca = db.session.get(CA, ca_id)
    true = ca.valid_from, ca.valid_to
    ca.valid_from, ca.valid_to = (at - timedelta(hours=5) for at in true)
    db.session.commit()
    return true


@pytest.mark.usefixtures('drop_new_cas_and_certificates')
def test_the_archive_of_a_shifted_database_is_restored_with_the_right_dates(app, create_ca):
    from services.backup_service import BackupService
    ca_id = create_ca(cn=f'dates-{uuid.uuid4().hex[:8]}')['id']
    with app.app_context():
        true = _shift_here(ca_id)
        service = BackupService()
        done = service.restore_backup(service.create_backup('Dates-password-1'), 'Dates-password-1')
        db.session.expire_all()
        ca = db.session.get(CA, ca_id)
        assert (ca.valid_from, ca.valid_to) == true
        assert done['repairs']['certificate_dates'] == {'certificate_authorities': 1}


@pytest.mark.usefixtures('drop_new_cas_and_certificates')
def test_a_switch_of_database_hands_over_the_right_dates(app, create_ca, tmp_path):
    from services.database_admin.migration import migrate_data
    ca_id = create_ca(cn=f'dates-{uuid.uuid4().hex[:8]}')['id']
    with app.app_context():
        true = _shift_here(ca_id)
        url = f"sqlite:///{tmp_path / 'target.db'}"
        ok, message, stats = migrate_data(url)
        assert ok, message
        assert stats['dates_corrected'] == {'certificate_authorities': 1}
        engine = create_engine(url)
        with engine.connect() as conn:
            row = conn.execute(db.select(CA.valid_from, CA.valid_to).where(CA.id == ca_id)).one()
        engine.dispose()
        ca = db.session.get(CA, ca_id)
        ca.valid_from, ca.valid_to = true
        db.session.commit()
    assert tuple(row) == true
