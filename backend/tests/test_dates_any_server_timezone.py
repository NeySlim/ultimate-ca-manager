"""Every date UCM stores is naive UTC, whatever zone PostgreSQL works in: the columns have no
time zone, and a value carrying an offset is converted by the server to the zone of its session."""
import base64
import io
import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import DateTime, event, text

from models import CA, Certificate, SCEPRequest, db
from tests import pg_app_harness
from utils.datetime_utils import utc_now

pytestmark = [
    pytest.mark.skipif(not pg_app_harness.ENABLED, reason='UCM_TEST_APP_PG_URL not set'),
    pytest.mark.usefixtures('drop_new_cas_and_certificates'),
]

ZONES = ('Europe/Paris', 'America/New_York', 'Asia/Kolkata')
NO_EXPIRY = datetime(9999, 12, 31, 23, 59, 59)

# (table, notBefore, notAfter, certificate): the columns read back as text, never as a Python date
STORED = {
    'certificate_authorities': ('valid_from', 'valid_to', 'crt'),
    'certificates': ('valid_from', 'valid_to', 'crt'),
    'auth_certificates': ('valid_from', 'valid_until', 'cert_pem'),
    'trusted_certificates': ('not_before', 'not_after', 'certificate_pem'),
}


@contextmanager
def session_zone(engine, zone):
    """Every connection of *engine* works in *zone*, set after UCM opened it: what a pooler
    that loses the session settings, or a SET in a statement, would leave."""
    def listener(dbapi_connection, _record):
        with dbapi_connection.cursor() as cursor:
            cursor.execute(f"SET TIME ZONE '{zone}'")
        dbapi_connection.commit()
    event.listen(engine, 'connect', listener)
    engine.dispose()
    try:
        yield
    finally:
        event.remove(engine, 'connect', listener)
        engine.dispose()


@pytest.fixture(params=ZONES)
def zone(app, request):
    with app.app_context():
        engine = db.engine
        db.session.remove()
        with session_zone(engine, request.param):
            assert db.session.execute(text('SHOW timezone')).scalar() == request.param
            db.session.remove()
            yield request.param
            db.session.remove()


def _load(blob):
    raw = bytes(blob) if isinstance(blob, (bytes, memoryview)) else blob.encode()
    if not raw.lstrip().startswith(b'-----'):
        raw = base64.b64decode(raw)
    return x509.load_pem_x509_certificate(raw)


def _shifted(table, where='TRUE', **params):
    """(id, stored, in the certificate) of the rows whose dates are not those of their certificate."""
    start, end, blob = STORED[table]
    shape = "'YYYYMMDDHH24MISS'"
    rows = db.session.execute(text(
        f'SELECT id, to_char({start}, {shape}), to_char({end}, {shape}), {blob} FROM {table} '
        f'WHERE {blob} IS NOT NULL AND {where}'), params).fetchall()
    assert rows, f'no row read in {table}'
    out = []
    for row_id, stored_from, stored_to, pem in rows:
        cert = _load(pem)
        true = tuple(d.strftime('%Y%m%d%H%M%S') for d in (cert.not_valid_before_utc, cert.not_valid_after_utc))
        if (stored_from, stored_to) != true:
            out.append((row_id, (stored_from, stored_to), true))
    return out


def _ok(response, *codes):
    assert response.status_code in (codes or (200, 201)), response.data
    body = json.loads(response.data)
    return body.get('data', body)


def _name(prefix):
    return f'{prefix}-{uuid.uuid4().hex[:8]}.example.test'


def _csr(cn):
    key = ec.generate_private_key(ec.SECP256R1())
    return key, x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])).sign(key, hashes.SHA256())


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _foreign_cert(cn, ca=False, not_after=NO_EXPIRY):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(utc_now() - timedelta(hours=1))
            .not_valid_after(not_after)
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))


def _usr_cert_pem(ca_id, cn):
    from utils.key_codec import load_pem_bytes
    ca = db.session.get(CA, ca_id)
    key, csr = _csr(cn)
    now = utc_now()
    issuer = _load(ca.crt)
    return _pem(x509.CertificateBuilder().subject_name(csr.subject).issuer_name(issuer.subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now).not_valid_after(now + timedelta(days=20))
                .sign(serialization.load_pem_private_key(load_pem_bytes(ca.prv), None), hashes.SHA256()))


@pytest.fixture(scope='module')
def root(create_ca):
    return create_ca(cn=_name('tz-root'), keyType='EC', keySize='P-256')


# --- the general guards: a write added tomorrow is covered without a line here --------------

def test_no_column_holds_a_time_zone(app):
    """The other half of the rule: a TIMESTAMPTZ column would be read back in the session's zone."""
    with app.app_context():
        assert [str(c) for t in db.metadata.sorted_tables for c in t.columns
                if isinstance(c.type, DateTime) and c.type.timezone] == []
        assert db.session.execute(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND data_type = 'timestamp with time zone'")).fetchall() == []


def _date_columns():
    return [c for t in db.metadata.sorted_tables for c in t.columns if isinstance(c.type, DateTime)]


@pytest.mark.parametrize('offset', [0, 5.5, -8])
def test_a_date_with_an_offset_lands_in_utc_in_every_column(app, zone, offset):
    """Through each DateTime column's own type, in an INSERT and in a comparison."""
    instant = datetime(2026, 7, 1, 12, 30, 15, 250000, tzinfo=timezone.utc)
    aware = instant.astimezone(timezone(timedelta(hours=offset)))
    naive = instant.replace(tzinfo=None)
    with app.app_context():
        columns = _date_columns()
        assert len(columns) > 100
        with db.engine.connect() as conn:
            for column in columns:
                conn.execute(text('CREATE TEMP TABLE IF NOT EXISTS probe (id INT, at TIMESTAMP) ON COMMIT DROP'))
                probe = db.table('probe', db.column('id'), db.column('at', column.type))
                conn.execute(probe.insert().values(id=1, at=aware))
                assert conn.execute(db.select(probe.c.at)).scalar() == naive, column
                assert conn.execute(db.select(db.func.count()).select_from(probe).where(
                    probe.c.at == aware, probe.c.at <= aware)).scalar() == 1, column
                conn.execute(probe.delete())


def test_a_raw_statement_a_batch_and_a_list_land_in_utc(app, zone):
    aware = datetime(2026, 1, 1, 2, 0, tzinfo=timezone(timedelta(hours=2)))
    with app.app_context(), db.engine.connect() as conn:
        conn.execute(text('CREATE TEMP TABLE probe (id INT, at TIMESTAMP) ON COMMIT DROP'))
        conn.execute(text('INSERT INTO probe VALUES (1, :at)'), {'at': aware})
        conn.execute(text('INSERT INTO probe VALUES (:id, :at)'), [{'id': i, 'at': aware} for i in (2, 3)])
        conn.exec_driver_sql('INSERT INTO probe VALUES (4, %b)', (aware,))
        conn.exec_driver_sql('INSERT INTO probe VALUES (5, %t)', (aware,))
        assert {r[0] for r in conn.execute(text('SELECT at FROM probe'))} == {datetime(2026, 1, 1)}
        assert conn.execute(text('SELECT count(*) FROM probe WHERE at = :at AND NOT at < :at'), {'at': aware}).scalar() == 5
        assert conn.execute(text('SELECT count(*) FROM probe WHERE at = ANY(:ats)'), {'ats': [aware]}).scalar() == 5


def _engines(url):
    """Every way the product opens PostgreSQL, by name."""
    import migration_runner
    from services.database_admin import migration as admin
    yield 'migration runner', migration_runner.create_engine(migration_runner.sqlalchemy_url(url))
    yield 'backend switch target', admin.create_engine(admin.sqlalchemy_url(url))
    yield 'application', db.engine


@pytest.mark.parametrize('server_zone', ZONES)
def test_every_connection_works_in_utc_whatever_the_server_says(app, server_zone):
    """now() and CURRENT_TIMESTAMP, written by the server itself, follow the session's zone."""
    from boot_config import open_boot_database
    import os
    url = pg_app_harness.app_url()
    zoned = url.replace('options=', f'options=-ctimezone%3D{server_zone.replace("/", "%2F")}%20')
    with app.app_context():
        for name, engine in _engines(zoned):
            with engine.connect() as conn:
                assert conn.execute(text('SHOW timezone')).scalar() == 'UTC', name
                assert abs((conn.execute(text('SELECT LOCALTIMESTAMP')).scalar() - utc_now()).total_seconds()) < 60
        with pytest.MonkeyPatch.context() as patch:
            patch.setitem(os.environ, 'DATABASE_URL', zoned)
            with open_boot_database(os.environ['DATA_DIR']) as boot:
                assert boot.rows('SHOW timezone', ())[0][0] == 'UTC'


@pytest.mark.parametrize('scheme', ['postgresql', 'postgres', 'postgresql+psycopg2', 'postgresql+psycopg'])
def test_every_spelling_of_the_url_is_pinned_to_utc(scheme):
    """In a process of its own: the pin lasts as long as the process."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    code = ("import os, sys; from datetime import datetime, timedelta, timezone; import psycopg; "
            "from utils.db_url import sqlalchemy_url; sqlalchemy_url(sys.argv[1] + '://u@h/d'); "
            "at = datetime(2026, 1, 1, 2, tzinfo=timezone(timedelta(hours=2))); "
            "print(os.environ.get('PGTZ'), psycopg.adapt.Transformer().get_dumper(at, psycopg.adapt.PyFormat.TEXT).dump(at).decode())")
    env = {k: v for k, v in os.environ.items() if k != 'PGTZ'}
    run = subprocess.run([sys.executable, '-c', code, scheme], env=env, capture_output=True, text=True,
                         cwd=Path(__file__).parent.parent)
    assert run.stdout.strip() == 'UTC 2026-01-01 00:00:00', run.stderr


# --- the paths a user takes ---------------------------------------------------------------

def test_a_ca_keeps_the_dates_of_its_certificate(auth_client, zone, create_ca):
    ca = create_ca(cn=_name('tz-ca'), keyType='EC', keySize='P-256')
    assert _shifted('certificate_authorities', 'id = :id', id=ca['id']) == []


def test_imported_certificates_and_cas_keep_their_dates(auth_client, zone):
    leaf, ca, smart_leaf, smart_ca = (_foreign_cert(_name('tz-import'), ca=is_ca) for is_ca in (False, True) * 2)
    for cert in (leaf, ca):
        _ok(auth_client.post('/api/v2/certificates/import', data={'pem_content': _pem(cert)}))
    _ok(auth_client.post('/api/v2/import/execute', json={'content': _pem(smart_leaf) + _pem(smart_ca)}))
    for table, certs in (('certificates', (leaf, smart_leaf)), ('certificate_authorities', (ca, smart_ca))):
        names = [c.subject.rfc4514_string() for c in certs]
        assert _shifted(table, 'subject = ANY(:names)', names=names) == []
        assert Certificate.query.filter(Certificate.subject.in_(names)).count() + CA.query.filter(
            CA.subject.in_(names)).count() == 2
    _ok(auth_client.get('/api/v2/certificates?per_page=100'))
    _ok(auth_client.get('/api/v2/cas?per_page=100'))


def test_issued_certificates_keep_their_dates(app, client, auth_client, create_cert, zone, root):
    from services.ca_service import CAService
    created = create_cert(cn=_name('tz-issued'), ca_id=root['id'])
    _, csr = _csr(_name('tz-csr'))
    row = _ok(auth_client.post('/api/v2/csrs/upload', json={
        'pem': csr.public_bytes(serialization.Encoding.PEM).decode(), 'name': 'tz csr'}))
    _ok(auth_client.post(f"/api/v2/csrs/{row['id']}/sign", json={'ca_id': root['id'], 'validity_days': 30}))
    # the signature EST and WSTEP share; ACME goes through CertificateService.sign_csr, as the CSR above
    _, csr = _csr(_name('tz-protocol'))
    CAService.sign_csr_from_crypto(ca=db.session.get(CA, root['id']), csr=csr, validity_days=30, source='est')
    db.session.commit()
    assert _shifted('certificates', 'caref = :ref', ref=root['refid']) == []
    assert Certificate.query.filter_by(caref=root['refid']).count() >= 3
    assert created['id']


def test_est_and_scep_enrolments_keep_their_dates(app, client, auth_client, zone, create_ca):
    from tests.test_scep_profile_on_approval import _request
    from models import SystemConfig
    ca = create_ca(cn=_name('tz-scep'))
    keys = ('est_enabled', 'est_ca_refid', 'est_username', 'est_password', 'est_validity_days')
    previous = {row.key: row.value for row in SystemConfig.query.filter(SystemConfig.key.in_(keys))}

    def settings(values):
        SystemConfig.query.filter(SystemConfig.key.in_(keys)).delete(synchronize_session=False)
        db.session.add_all([SystemConfig(key=key, value=value) for key, value in values.items()])
        db.session.commit()
    settings(dict(zip(keys, ('true', ca['refid'], 'tz-user', 'tz-password', '30'))))
    try:
        _, csr = _csr(_name('tz-est'))
        r = client.post('/.well-known/est/simpleenroll', content_type='application/pkcs10',
                        data=base64.b64encode(csr.public_bytes(serialization.Encoding.DER)),
                        headers={'Authorization': 'Basic ' + base64.b64encode(b'tz-user:tz-password').decode()})
        assert r.status_code == 200, r.data
    finally:
        settings(previous)
    approved, rejected = (_request(app, ca['id'], _name('tz-scep')) for _ in range(2))
    before = utc_now()
    _ok(auth_client.post(f'/api/v2/scep/{approved}/approve', json={}))
    _ok(auth_client.post(f'/api/v2/scep/{rejected}/reject', json={'reason': 'no'}))
    assert _shifted('certificates', 'caref = :ref', ref=ca['refid']) == []
    assert Certificate.query.filter_by(caref=ca['refid']).count() == 2
    for row in SCEPRequest.query.filter(SCEPRequest.id.in_((approved, rejected))):
        assert before - timedelta(seconds=1) <= row.approved_at <= utc_now(), row.status
        db.session.delete(row)
    db.session.commit()


def test_mtls_enrolments_keep_the_dates_of_their_certificate(app, auth_client, create_user, zone, root):
    user = create_user(username=f'tz{uuid.uuid4().hex[:8]}')
    pems = [_usr_cert_pem(root['id'], _name('tz-user')) for _ in range(2)]
    _ok(auth_client.post('/api/v2/mtls/enroll-import', json={'password': 'changeme123', 'pem': pems[0]}))
    url = f"/api/v2/users/{user['id']}/mtls/certificates"
    _ok(auth_client.post(url, json={'mode': 'import', 'pem': pems[1], 'name': 'tz'}))
    _ok(auth_client.post(url, json={'mode': 'generate', 'ca_id': root['id'], 'name': _name('tz-gen')}))
    made = Certificate.query.filter_by(caref=root['refid'], cert_type='usr_cert').order_by(Certificate.id.desc()).first()
    assert made is not None
    from models.auth_certificate import AuthCertificate
    ids = [r.id for r in AuthCertificate.query.order_by(AuthCertificate.id.desc()).limit(3)]
    try:
        assert _shifted('auth_certificates', 'id = ANY(:ids)', ids=ids) == []
        assert _shifted('certificates', 'caref = :ref', ref=root['refid']) == []
    finally:
        AuthCertificate.query.filter(AuthCertificate.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


def test_trust_store_entries_keep_the_dates_of_their_certificate(auth_client, zone, root):
    from models import TrustedCertificate
    added, uploaded = _foreign_cert(_name('tz-anchor'), ca=True), _foreign_cert(_name('tz-anchor'), ca=True)
    ids = [_ok(auth_client.post('/api/v2/truststore', json={
        'name': _name('tz'), 'certificate_pem': _pem(added), 'purpose': 'custom'}))['id']]
    ids.append(_ok(auth_client.post('/api/v2/truststore/import', content_type='multipart/form-data', data={
        'file': (io.BytesIO(_pem(uploaded).encode()), 'anchor.pem'), 'name': _name('tz')}))['id'])
    try:
        assert _shifted('trusted_certificates', 'id = ANY(:ids)', ids=ids) == []
        assert '9999-12-31T23:59:59Z' in json.dumps(_ok(auth_client.get('/api/v2/truststore?per_page=100')))
    finally:
        TrustedCertificate.query.filter(TrustedCertificate.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


def test_a_revoked_certificate_stays_on_the_crl_until_it_expires(auth_client, zone, root, monkeypatch):
    """RFC 5280 s3.3: west of UTC an entry left the CRL hours before the end of its certificate."""
    from services.crl import query
    from services.ca_service import CAService
    cn = _name('tz-revoked')
    CAService.sign_csr_from_crypto(ca=db.session.get(CA, root['id']), csr=_csr(cn)[1], validity_days=30, source='est')
    db.session.commit()
    cert = Certificate.query.filter_by(subject_cn=cn).one()
    cert_id, held = cert.id, _load(cert.crt)
    _ok(auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'keyCompromise'}))
    for minutes, listed in ((-30, True), (30, False)):
        at = (held.not_valid_after_utc + timedelta(minutes=minutes)).replace(tzinfo=None)
        monkeypatch.setattr(query, 'utc_now', lambda: at)
        entries = query.CRLQueryMixin.get_revoked_certificates(root['id'])
        assert (held.serial_number in {query.resolve_record_serial(e) for e in entries}) is listed, minutes


def test_once_the_dates_are_right_the_next_crl_lists_the_certificate_again(app, auth_client, root, monkeypatch):
    """Nothing keeps the former decision: the scheduled CRL is signed from the dates read at that time."""
    from models.crl import CRLMetadata
    from services.ca_service import CAService
    from services.crl import query
    from services.crl_scheduler_task import CRLSchedulerTask
    from utils import certificate_dates
    with app.app_context():
        ca = db.session.get(CA, root['id'])
        ca.cdp_enabled = True
        cn = _name('tz-back')
        CAService.sign_csr_from_crypto(ca=ca, csr=_csr(cn)[1], validity_days=30, source='est')
        db.session.commit()
        cert = Certificate.query.filter_by(subject_cn=cn).one()
        cert_id, held = cert.id, _load(cert.crt)
        _ok(auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'keyCompromise'}))
        # As a server in New York stored both: five hours, or four, before the end
        for table, key in (('certificates', 'id'), ('revoked_serials', 'certificate_id')):
            db.session.execute(text(f"UPDATE {table} SET valid_to = (valid_to AT TIME ZONE 'UTC') "
                                    f"AT TIME ZONE 'America/New_York' WHERE {key} = :id"), {'id': cert_id})
        db.session.commit()
        at = (held.not_valid_after_utc - timedelta(hours=1)).replace(tzinfo=None)
        monkeypatch.setattr(query, 'utc_now', lambda: at)

        def scheduled_crl():
            CRLMetadata.query.filter_by(ca_id=root['id']).update({'next_update': utc_now() - timedelta(minutes=1)})
            db.session.commit()
            CRLSchedulerTask.execute()
            db.session.expire_all()
            last = CRLMetadata.query.filter_by(ca_id=root['id'], is_delta=False).order_by(CRLMetadata.id.desc()).first()
            assert last.next_update > utc_now()
            return x509.load_pem_x509_crl(last.crl_pem.encode()).get_revoked_certificate_by_serial_number(held.serial_number)
        assert scheduled_crl() is None
        db.session.execute(text('DELETE FROM system_config WHERE key = :k'), {'k': certificate_dates.DONE_KEY})
        db.session.commit()
        corrected = certificate_dates.correct_once(db.engine).corrected  # with the rows other tests gave dates to
        assert corrected['certificates'] >= 1 and corrected['revoked_serials'] >= 1
        assert scheduled_crl() is not None


@pytest.mark.parametrize('how', ['deleted', 'renewed'])
def test_a_revocation_whose_certificate_is_gone_stays_on_the_crl_until_its_end(app, auth_client, create_cert, root, monkeypatch, how):
    """As New York stored it, the record ended four or five hours before the certificate it speaks of."""
    from services.crl import query
    from utils import certificate_dates
    with app.app_context():
        cn = _name('tz-gone')
        cert = db.session.get(Certificate, create_cert(cn=cn, ca_id=root['id'])['id'])
        cert_id, serial, held = cert.id, cert.serial_number, _load(cert.crt)
        if how == 'deleted':
            _ok(auth_client.post(f'/api/v2/certificates/{cert_id}/revoke', json={'reason': 'keyCompromise'}))
            db.session.execute(text("UPDATE certificates SET valid_to = now() - interval '1 day' WHERE id = :i"), {'i': cert_id})
            db.session.commit()
            assert auth_client.delete(f'/api/v2/certificates/{cert_id}').status_code in (200, 204)
        else:
            from services.cert.renewal import renew_certificate_in_place
            renew_certificate_in_place(cert, username='admin', rekey=True)
        shifted = db.session.execute(text("UPDATE revoked_serials SET valid_to = (CAST(:end AS timestamp) AT TIME ZONE 'UTC') "
                                "AT TIME ZONE 'America/New_York' WHERE serial_number = :s"),
                           {'end': held.not_valid_after_utc.replace(tzinfo=None), 's': serial}).rowcount
        assert shifted == 1
        db.session.execute(text('DELETE FROM system_config WHERE key = :k'), {'k': certificate_dates.DONE_KEY})
        db.session.commit()
        at = (held.not_valid_after_utc - timedelta(hours=1)).replace(tzinfo=None)
        monkeypatch.setattr(query, 'utc_now', lambda: at)

        def listed():
            db.session.expire_all()
            return held.serial_number in {query.resolve_record_serial(e)
                                          for e in query.CRLQueryMixin.get_revoked_certificates(root['id'])}
        assert not listed()
        db.session.commit()
        assert certificate_dates.correct_once(db.engine).prolonged >= 1
        assert listed()


def test_a_revoked_ssh_certificate_stays_in_the_krl_until_it_expires(app, auth_client):
    """As New York stored it, the row passed for expired, could be deleted, and left the KRL."""
    from models.ssh import SSHCertificate
    from tests.test_ssh import _create_ssh_ca, _generate_test_ssh_key, post_json
    from utils import certificate_dates
    with app.app_context():
        ca = _create_ssh_ca(auth_client, descr=_name('tz-ssh'))
        cert_id = _ok(post_json(auth_client, '/api/v2/ssh/certificates', {
            'ca_id': ca['id'], 'public_key': _generate_test_ssh_key(), 'cert_type': 'user', 'principals': ['tz'],
            'validity_seconds': 7200}))['id']
        _ok(post_json(auth_client, f'/api/v2/ssh/certificates/{cert_id}/revoke', {'reason': 'unspecified'}))
        before = db.session.get(SSHCertificate, cert_id).valid_to
        db.session.execute(text("UPDATE ssh_certificates SET valid_from = valid_from - interval '5 hours', "
                                "valid_to = valid_to - interval '5 hours' WHERE id = :i"), {'i': cert_id})
        db.session.execute(text('DELETE FROM system_config WHERE key = :k'), {'k': certificate_dates.DONE_KEY})
        db.session.commit()
        assert db.session.get(SSHCertificate, cert_id).valid_to < utc_now()
        db.session.commit()
        assert certificate_dates.correct_once(db.engine).corrected['ssh_certificates'] >= 1
        db.session.expire_all()
        assert db.session.get(SSHCertificate, cert_id).valid_to == before
        r = auth_client.delete(f'/api/v2/ssh/certificates/{cert_id}')
        assert r.status_code == 409 and 'stays in the KRL' in r.get_json()['message']


def test_a_start_puts_right_the_dates_an_earlier_version_stored(app, root):
    """RFC 5280 s3.3: what the next CRL reads is right before anything is served."""
    from app import create_app
    from utils import certificate_dates
    with app.app_context():
        db.session.execute(text("UPDATE certificate_authorities SET valid_to = valid_to - interval '5 hours' "
                                'WHERE id = :id'), {'id': root['id']})
        db.session.execute(text('DELETE FROM system_config WHERE key = :k'), {'k': certificate_dates.DONE_KEY})
        db.session.commit()
        assert _shifted('certificate_authorities', 'id = :id', id=root['id'])
        db.session.remove()
        pg_app_harness.session_app(create_app, 'testing')
        assert _shifted('certificate_authorities', 'id = :id', id=root['id']) == []
        assert db.session.execute(text('SELECT count(*) FROM system_config WHERE key = :k'),
                                  {'k': certificate_dates.DONE_KEY}).scalar() == 1
