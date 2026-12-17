"""A sub-CA written under a parent another request deleted meanwhile (#490) answers 409, not 500:
a CSR signed as an intermediate CA, and a sub-CA imported by the CA import or the smart import."""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import delete, event, inspect
from sqlalchemy.orm import Session

from models import CA, Certificate, db
from tests.fixtures.cross_pki import make_cert, new_key, pem
from tests.test_backfill_cross_dupes import _row

pytestmark = [
    pytest.mark.usefixtures('drop_new_cas_and_certificates'),
]


class _Vanish:
    """Another transaction deletes the CA ``ca_id`` just before a CA naming a parent is written."""

    def __init__(self, ca_id):
        self.ca_id, self.done = ca_id, False

    def __call__(self, session, context, instances):
        named = [o for o in list(session.new) + list(session.dirty) if isinstance(o, CA) and o.caref
                 and (o in session.new or inspect(o).attrs.caref.history.has_changes())]
        if not self.done and named:
            self.done = True
            with db.engine.begin() as other:
                other.execute(delete(CA.__table__).where(CA.__table__.c.id == self.ca_id))

    def __enter__(self):
        event.listen(Session, 'before_flush', self)
        return self

    def __exit__(self, *exc):
        if event.contains(Session, 'before_flush', self):
            event.remove(Session, 'before_flush', self)


def _stored_parent(app):
    tag = uuid.uuid4().hex[:6]
    key = new_key()
    cert = make_cert(f'Gone490 parent {tag}', key)
    with app.app_context():
        parent_id = _row(cert, key)
    return parent_id, cert, key, tag


def _subordinate_pem(cert, key, tag):
    return pem(make_cert(f'Gone490 sub {tag}', new_key(), cert.subject.rfc4514_string()[3:], key, path_length=0))


def _no_sub(app, tag):
    with app.app_context():
        return CA.query.filter(CA.descr.like(f'%Gone490 sub {tag}%')).count() == 0


@pytest.mark.parametrize('gone', ['parent', 'issuer'])
def test_a_csr_signed_under_a_vanished_ca_answers_409(app, auth_client, monkeypatch, gone):
    """The sign's own savepoint shares SQLite's one test connection with any other: the race is
    staged by what the write raises (ParentGone at the sub-CA's flush, IssuerGone at the count)."""
    from models.ca_parent_lock import ParentGone
    from services.cert_service import CertificateService
    from utils.ca_serial_counter import IssuerGone
    parent_id, _, _, tag = _stored_parent(app)
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f'Gone490 sub {tag}')]))
           .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
           .sign(key, hashes.SHA256()))
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr=f'Gone490 sub {tag}', source='manual',
                          imported_from='csr',
                          csr=base64.b64encode(csr.public_bytes(serialization.Encoding.PEM)).decode())
        db.session.add(row)
        db.session.commit()
        csr_id = row.id

    def vanished(**kwargs):
        raise (ParentGone if gone == 'parent' else IssuerGone)('The CA was deleted meanwhile')
    monkeypatch.setattr(CertificateService, 'sign_csr', staticmethod(vanished))
    r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={
        'ca_id': parent_id, 'cert_type': 'intermediate_ca', 'validity_days': 365})
    assert r.status_code == 409, r.data
    assert r.get_json()['message'] == 'The signing CA was deleted meanwhile'


def test_a_sub_ca_imported_under_a_vanished_parent_answers_409(app, auth_client):
    parent_id, cert, key, tag = _stored_parent(app)
    with _Vanish(parent_id) as vanish:
        r = auth_client.post('/api/v2/cas/import', data={'pem_content': _subordinate_pem(cert, key, tag)},
                             content_type='multipart/form-data')
    assert vanish.done
    assert r.status_code == 409, r.data
    assert r.get_json()['message'] == 'The parent CA was deleted meanwhile'
    assert _no_sub(app, tag)


def test_a_sub_ca_smart_imported_under_a_vanished_parent_answers_409(app, auth_client):
    parent_id, cert, key, tag = _stored_parent(app)
    with _Vanish(parent_id) as vanish:
        r = auth_client.post('/api/v2/import/execute', data=json.dumps({
            'content': _subordinate_pem(cert, key, tag), 'options': {'import_cas': True}}),
            content_type='application/json')
    assert vanish.done
    assert r.status_code == 409, r.data
    assert r.get_json()['message'] == 'The parent CA was deleted meanwhile'
    assert _no_sub(app, tag)


def _pending_sub(app, tag, renewal=False):
    """A CA waiting for its first certificate, or (``renewal``) holding one with a renewal request
    out and no parent yet, its key held; and the certificate its parent signed."""
    parent_id, cert, key, _ = _stored_parent(app)
    sub_key = new_key()
    issuer_cn = cert.subject.rfc4514_string()[3:]
    sub_cert = make_cert(f'Gone490 sub {tag}', sub_key, issuer_cn, key, path_length=0)
    # The held certificate is the earlier one: an install never rolls a CA back (#504)
    old = make_cert(f'Gone490 sub {tag}', sub_key, issuer_cn, key, path_length=0,
                    not_before=datetime.now(timezone.utc) - timedelta(days=2)) if renewal else None
    with app.app_context():
        row = CA(refid=str(uuid.uuid4()), descr=f'Gone490 pending {tag}', serial=0,
                 crt=base64.b64encode(pem(old).encode()).decode() if old else '',
                 serial_number=str(old.serial_number) if old else None,
                 prv=_stored_key(sub_key), subject=sub_cert.subject.rfc4514_string(),
                 csr=base64.b64encode(b'outstanding').decode())
        db.session.add(row)
        db.session.commit()
        return parent_id, row.id, pem(sub_cert), (row.crt if old else '')


def _stored_key(key):
    from utils.key_codec import store_pem_bytes
    return store_pem_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))


def _unchanged(app, ca_id, crt):
    with app.app_context():
        row = db.session.get(CA, ca_id)
        return row is not None and row.crt == crt and row.caref is None


@pytest.mark.parametrize('route', ['install', 'import', 'certificate_import'])
@pytest.mark.parametrize('renewal', [False, True], ids=['first', 'renewal'])
def test_a_ca_completed_under_a_vanished_parent_answers_409(app, auth_client, route, renewal):
    """The first certificate (its parent locked at an autoflush) or a renewal (at the commit)."""
    tag = uuid.uuid4().hex[:6]
    parent_id, pending_id, sub_pem, crt = _pending_sub(app, tag, renewal)
    with _Vanish(parent_id) as vanish:
        if route == 'install':
            r = auth_client.post(f'/api/v2/cas/{pending_id}/certificate', json={'pem_content': sub_pem})
        else:
            url = '/api/v2/cas/import' if route == 'import' else '/api/v2/certificates/import'
            r = auth_client.post(url, data={'pem_content': sub_pem}, content_type='multipart/form-data')
    assert vanish.done
    assert r.status_code == 409, r.data
    assert r.get_json()['message'] == 'The parent CA was deleted meanwhile'
    assert _unchanged(app, pending_id, crt)
