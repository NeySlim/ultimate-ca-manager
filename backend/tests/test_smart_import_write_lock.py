"""A Smart Import holds SQLite's one write lock from its first write to its commit: what costs (the keys to
encrypt, the rows to build) is done before, and what it reads or records then does not grow by statement
with the number of certificates. It stays one transaction: everything is imported, or nothing."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import event

from models import CA, AuditLog, Certificate, db
from services.audit.chain import verify_chain
from services.smart_import import importer
from services.smart_import.importer import SmartImporter
from services.syslog_service import syslog_forwarder
from tests.test_smart_import_keys_once import _csr_pem, _key_pem

KEY = ec.generate_private_key(ec.SECP256R1())


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _cert(cn, key=KEY, issuer=None, serial=None, ca=False):
    issuer_cn, issuer_key = issuer or (cn, key)
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(_name(issuer_cn)).public_key(key.public_key())
            .serial_number(serial or x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=90)).add_extension(x509.BasicConstraints(ca, None), True)
            .sign(issuer_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())


@pytest.fixture
def bundle(app):
    """bundle(name, count) -> (CA, its certificates); what was imported is deleted after the test."""
    names = []

    def make(name, count):
        key = ec.generate_private_key(ec.SECP256R1())
        names.append(name)
        return (_cert(name, key, ca=True), [_cert(f'{i}.{name}', issuer=(name, key)) for i in range(count)], key)
    yield make
    with app.app_context():
        db.session.rollback()
        for name in names:
            for row in Certificate.query.filter(Certificate.subject_cn.like(f'%{name}')):
                db.session.delete(row)
            CA.query.filter(CA.subject == f'CN={name}').delete(synchronize_session=False)
        db.session.commit()


class _Held:
    """The statements from the first write to the commit."""

    def __init__(self):
        self.writing, self.done, self.statements = False, False, []

    def __enter__(self):
        event.listen(db.engine, 'before_cursor_execute', self._statement)
        event.listen(db.engine, 'commit', self._commit)
        return self

    def __exit__(self, *_exc):
        event.remove(db.engine, 'before_cursor_execute', self._statement)
        event.remove(db.engine, 'commit', self._commit)

    def _statement(self, conn, cursor, statement, params, context, many):
        if self.done:
            return
        self.writing = self.writing or statement.split(None, 1)[0] in ('INSERT', 'UPDATE', 'DELETE')
        if self.writing:
            self.statements.append(statement)

    def _commit(self, conn):
        self.done, self.writing = self.done or self.writing, False


def test_what_is_read_under_the_lock_does_not_grow_with_the_certificates(app, bundle):
    reads = []
    for name, count in (('few.lock.test', 3), ('many.lock.test', 40)):
        ca, leaves, _ = bundle(name, count)
        syslog_forwarder.postpone_reload()  # its settings are read again by the clock, not by certificate
        with app.app_context(), _Held() as held:
            result = SmartImporter().execute(ca + ''.join(leaves))
            assert (result.success, result.certificates_imported) == (True, count), result.errors
        reads.append(len([s for s in held.statements if s.startswith('SELECT')]))
    assert reads[0] == reads[1], reads


def test_no_key_is_encrypted_and_no_row_is_built_under_the_lock(app, bundle, monkeypatch):
    ca, leaves, ca_key = bundle('prep.lock.test', 0)
    key, request_key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    pair = _cert('a.prep.lock.test', key, issuer=('prep.lock.test', ca_key))
    done_while = []
    with app.app_context(), _Held() as held:
        real = importer._encrypt_prv
        monkeypatch.setattr(importer, '_encrypt_prv', lambda pem: done_while.append(held.writing) or real(pem))
        for build in ('_certificate_row', '_csr_row'):
            monkeypatch.setattr(SmartImporter, build, lambda self, *a, _real=getattr(SmartImporter, build):
                                done_while.append(held.writing) or _real(self, *a))
        result = SmartImporter().execute(ca + _key_pem(ca_key) + pair + _key_pem(key)
                                         + _csr_pem(request_key, 'b.prep.lock.test') + _key_pem(request_key))
        assert (result.success, result.keys_matched, result.csrs_imported) == (True, 3, 1), result.errors
    assert done_while == [False] * 5


def test_the_same_certificate_or_serial_twice_in_a_file_is_stored_once(app, bundle, monkeypatch):
    ca, (first, second), ca_key = bundle('twice.lock.test', 2)
    serial = x509.load_pem_x509_certificate(first.encode()).serial_number
    usurper = _cert('usurper.twice.lock.test', issuer=('twice.lock.test', ca_key), serial=serial)
    for together in (100, 1):  # in one insert, then one by one
        monkeypatch.setattr(importer, 'WRITTEN_TOGETHER', together)
        with app.app_context():
            result = SmartImporter().execute(ca + first + usurper + second + usurper, options={'skip_duplicates': False})
            assert result.success, result.errors
            assert result.certificates_imported == (2 if together == 100 else 0)
            skipped = [w for w in result.warnings if w.startswith('Skipped certificate')]
            assert len(skipped) == (2 if together == 100 else 4), result.warnings
            names = [db.session.get(Certificate, i).subject_cn for i in result.imported_ids['certificates']]
            assert names == (['0.twice.lock.test', '1.twice.lock.test'] if together == 100 else [])


def test_a_waiting_request_takes_the_first_certificate_of_its_key_only(app, bundle):
    ca, _, ca_key = bundle('waiting.lock.test', 0)
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        waiting = SmartImporter().execute(_csr_pem(key, 'r.waiting.lock.test') + _key_pem(key)).imported_ids['csrs']
        one, two = (_cert('r.waiting.lock.test', key, issuer=('waiting.lock.test', ca_key)) for _ in range(2))
        result = SmartImporter().execute(ca + one + two)
        assert result.success, result.errors
        ids = result.imported_ids['certificates']
        assert ids[0] == waiting[0] and len(set(ids)) == 2
        assert [db.session.get(Certificate, i).serial_number for i in ids] == [
            str(x509.load_pem_x509_certificate(pem.encode()).serial_number) for pem in (one, two)]
        assert result.keys_matched == 1


def test_the_ledger_of_an_import_is_sealed_in_order(app, bundle):
    ca, leaves, _ = bundle('ledger.lock.test', 12)
    with app.app_context():
        before = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        result = SmartImporter().execute(ca + ''.join(leaves), username='ledger')
        rows = AuditLog.query.filter(AuditLog.id > before, AuditLog.username == 'ledger').order_by(AuditLog.id).all()
        assert [(r.action, r.resource_id) for r in rows] == [('import_ca', str(result.imported_ids['cas'][0]))] + [
            ('import_certificate', str(i)) for i in result.imported_ids['certificates']]
        assert all(b.prev_hash == a.entry_hash for a, b in zip(rows, rows[1:]))
        report = verify_chain(rows, whole_table=False)
        assert report['valid'] and report['checked'] >= 13, report


def test_a_refusal_at_the_last_certificate_keeps_nothing(app, bundle, monkeypatch):
    ca, leaves, _ = bundle('nothing.lock.test', 5)
    monkeypatch.setattr(importer, 'WRITTEN_TOGETHER', 2)
    calls = []
    real = SmartImporter._import_certificates_together

    def last_one_fails(self, *args):
        calls.append(1)
        if len(calls) == 3:
            raise ValueError('refused')
        return real(self, *args)
    monkeypatch.setattr(SmartImporter, '_import_certificates_together', last_one_fails)
    with app.app_context():
        result = SmartImporter().execute(ca + ''.join(leaves))
        assert not result.success and result.certificates_imported == 0
        assert Certificate.query.filter(Certificate.subject_cn.like('%nothing.lock.test')).count() == 0
        assert CA.query.filter(CA.subject == 'CN=nothing.lock.test').count() == 0
