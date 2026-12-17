"""A certificate older than the one a CA holds for the same key never rolls the CA back (#504).

The manual imports and the dedicated upload refuse it, or one of the same notBefore, with 409
later_certificate_held; the very same certificate again changes nothing and keeps the CA's
request; a later one is installed.
"""
import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from tests.conftest import get_json
from tests.test_smart_import_pending_ca import (  # noqa: F401 - hsm_key is a fixture
    _csr_b64, _enc, _external_root, _gen, _name, _pem, hsm_key)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

IMPORTS = ['/api/v2/cas/import', '/api/v2/certificates/import']
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def _signed(cn, key, root, root_key, days_ago):
    """A CA certificate of *key* under *root*, notBefore *days_ago* days before NOW."""
    return (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(root.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(NOW - timedelta(days=days_ago)).not_valid_after(NOW + timedelta(days=60))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
                           critical=False)
            .sign(root_key, hashes.SHA256()))


def _ca(app, cn, *, csr=True, revoked=False, key=None, hsm_key_id=None, keyless=False, held_days=10):
    """An active CA holding C2 (notBefore 10 days ago) and its key, with or without a renewal request;
    with *hsm_key_id* the key is that HSM key's and no software key is stored."""
    root, root_key = _external_root(cn)
    key = key or _gen()
    held = _signed(cn, key, root, root_key, held_days)
    with app.app_context():
        from models import db, CA
        from services.import_service import extract_cert_info
        info = extract_cert_info(held)
        row = CA(refid=str(uuid.uuid4()), descr=cn, serial=0,
                 crt=base64.b64encode(_pem(held).encode()).decode(), prv=None if hsm_key_id or keyless else _enc(key),
                 hsm_key_id=hsm_key_id,
                 csr=_csr_b64(cn, key) if csr else None, subject=info['subject'], issuer=info['issuer'],
                 ski=info['ski'], serial_number=str(held.serial_number), imported_from='external_csr',
                 valid_from=info['valid_from'], valid_to=info['valid_to'])
        if revoked:
            row.revoked, row.revoke_reason = True, 'keyCompromise'
            row.revoked_at = NOW.replace(tzinfo=None)
        db.session.add(row)
        db.session.commit()
        return row.id, held, key, root, root_key


def _state(app, ca_id):
    with app.app_context():
        from models import db, CA
        db.session.expire_all()
        row = db.session.get(CA, ca_id)
        return dict(crt=row.crt, csr=row.csr, prv=row.prv, hsm_key_id=row.hsm_key_id, descr=row.descr,
                    description=row.description, caref=row.caref, serial_number=row.serial_number,
                    revoked=row.revoked, revoke_reason=row.revoke_reason, valid_from=row.valid_from)


def _code(response):
    return ((get_json(response) or {}).get('details') or {}).get('code')


def _post(auth_client, path, cert):
    return auth_client.post(path, data={'pem_content': _pem(cert)}, content_type='multipart/form-data')


def _upload(auth_client, ca_id, cert):
    return auth_client.post(f'/api/v2/cas/{ca_id}/certificate', json={'pem_content': _pem(cert)})


def _assert_later_held(response, ca_id, cn):
    assert response.status_code == 409, response.data
    assert _code(response) == 'later_certificate_held', response.data
    assert (f'CA "{cn}" (ID {ca_id}) already holds a certificate of this key issued no earlier than this one'
            in str(get_json(response)))


@pytest.mark.parametrize('path', IMPORTS)
def test_older_certificate_on_a_renewing_ca_is_refused(app, auth_client, path):
    cn = f'Later Csr {path[8:11]} 504'
    ca_id, _, key, root, root_key = _ca(app, cn)
    before = _state(app, ca_id)
    r = _post(auth_client, path, _signed(cn, key, root, root_key, 200))
    _assert_later_held(r, ca_id, cn)
    assert _state(app, ca_id) == before


@pytest.mark.parametrize('path', IMPORTS)
def test_older_certificate_on_a_ca_without_request_is_refused(app, auth_client, path):
    cn = f'Later NoCsr {path[8:11]} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False, revoked=True)
    before = _state(app, ca_id)
    r = _post(auth_client, path, _signed(cn, key, root, root_key, 200))
    _assert_later_held(r, ca_id, cn)
    assert _state(app, ca_id) == before and before['revoked'] is True


@pytest.mark.parametrize('path', IMPORTS)
def test_same_certificate_again_keeps_the_request(app, auth_client, path):
    cn = f'Later Same {path[8:11]} 504'
    ca_id, held, *_ = _ca(app, cn)
    before = _state(app, ca_id)
    r = _post(auth_client, path, held)
    assert r.status_code == 200, r.data
    assert _state(app, ca_id) == before and before['csr']


@pytest.mark.parametrize('path', IMPORTS)
def test_certificate_of_another_key_keeps_its_refusal(app, auth_client, path):
    """Same subject, another key, on a CA holding a request: refused by the key check, never re-keyed."""
    cn = f'Later Other {path[8:11]} 504'
    ca_id, _, _, root, root_key = _ca(app, cn)
    before = _state(app, ca_id)
    r = _post(auth_client, path, _signed(cn, _gen(), root, root_key, 1))
    assert r.status_code == 400, r.data
    assert 'public key does not match' in str(get_json(r)), r.data
    assert _state(app, ca_id) == before


@pytest.mark.parametrize('path', IMPORTS)
def test_later_certificate_is_installed(app, auth_client, path):
    cn = f'Later Newer {path[8:11]} 504'
    ca_id, _, key, root, root_key = _ca(app, cn)
    newer = _signed(cn, key, root, root_key, 1)
    r = _post(auth_client, path, newer)
    assert r.status_code == 200, r.data
    after = _state(app, ca_id)
    assert after['serial_number'] == str(newer.serial_number) and after['csr'] is None


@pytest.mark.parametrize('path', IMPORTS)
@pytest.mark.parametrize('csr', [True, False])
def test_same_date_other_serial_is_refused(app, auth_client, path, csr):
    """One rule on every path: only a strictly later notBefore replaces the certificate a CA holds."""
    cn = f'Later Equal {path[8:11]} {csr} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=csr)
    before = _state(app, ca_id)
    r = _post(auth_client, path, _signed(cn, key, root, root_key, 10))
    _assert_later_held(r, ca_id, cn)
    assert _state(app, ca_id) == before


@pytest.mark.parametrize('days_ago', [200, 10])
def test_upload_of_an_older_or_same_date_certificate_is_refused(app, auth_client, days_ago):
    cn = f'Later Upload {days_ago} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, revoked=True)
    before = _state(app, ca_id)
    r = _upload(auth_client, ca_id, _signed(cn, key, root, root_key, days_ago))
    _assert_later_held(r, ca_id, cn)
    assert _state(app, ca_id) == before


def test_upload_of_the_same_certificate_keeps_the_request(app, auth_client):
    cn = 'Later Upload Same 504'
    ca_id, held, *_ = _ca(app, cn)
    before = _state(app, ca_id)
    r = _upload(auth_client, ca_id, held)
    assert r.status_code == 200, r.data
    assert _state(app, ca_id) == before and before['csr']


def test_upload_of_a_later_certificate_is_installed(app, auth_client):
    cn = 'Later Upload Newer 504'
    ca_id, _, key, root, root_key = _ca(app, cn)
    newer = _signed(cn, key, root, root_key, 1)
    r = _upload(auth_client, ca_id, newer)
    assert r.status_code == 200, r.data
    assert _state(app, ca_id)['serial_number'] == str(newer.serial_number)


@pytest.mark.parametrize('case, installs', [('older', False), ('same_date', False), ('same', False),
                                            ('newer', True)])
def test_smart_import_and_upload_agree(app, auth_client, case, installs):
    """The smart import (ca_awaits_certificate) and the dedicated upload install the same certificates."""
    verdicts = []
    for route in ('smart', 'upload'):
        cn = f'Later Agree {case} {route} 504'
        ca_id, held, key, root, root_key = _ca(app, cn)
        cert = held if case == 'same' else _signed(
            cn, key, root, root_key, {'older': 200, 'same_date': 10, 'newer': 1}[case])
        before = _state(app, ca_id)
        if route == 'smart':
            r = auth_client.post('/api/v2/import/execute',
                                 json={'content': _pem(cert), 'options': {'import_cas': True}})
            assert r.status_code == 200, r.data
        else:
            r = _upload(auth_client, ca_id, cert)
            assert r.status_code in (200, 409), r.data
        verdicts.append(_state(app, ca_id) != before)
    assert verdicts == [installs, installs], verdicts


def _replace(auth_client, route, ca_id, cert):
    if route == 'upload':
        return auth_client.post(f'/api/v2/cas/{ca_id}/certificate',
                                json={'pem_content': _pem(cert), 'cross_mode': 'replace'})
    path = '/api/v2/certificates/import' if route == 'certs' else '/api/v2/cas/import'
    return auth_client.post(path, data={'pem_content': _pem(cert), 'cross_mode': 'replace'},
                            content_type='multipart/form-data')


@pytest.mark.parametrize('route, csr', [('import', True), ('import', False), ('upload', True),
                                        ('certs', True), ('certs', False)])
def test_replace_installs_an_earlier_certificate_of_another_issuer(app, auth_client, route, csr):
    """cross_mode=replace takes back a certificate of another issuer, earlier or not, as in 3.9."""
    cn = f'Later Replace {route} {csr} 504'
    ca_id, _, key, *_ = _ca(app, cn, csr=csr)
    other, other_key = _external_root(f'Other {cn}')
    earlier = _signed(cn, key, other, other_key, 200)
    r = _replace(auth_client, route, ca_id, earlier)
    assert r.status_code == 200, r.data
    assert _state(app, ca_id)['serial_number'] == str(earlier.serial_number)


@pytest.mark.parametrize('route', ['import', 'upload', 'certs'])
def test_replace_keeps_refusing_an_earlier_certificate_of_the_same_issuer(app, auth_client, route):
    cn = f'Later Replace Same {route} 504'
    ca_id, _, key, root, root_key = _ca(app, cn)
    before = _state(app, ca_id)
    r = _replace(auth_client, route, ca_id, _signed(cn, key, root, root_key, 200))
    _assert_later_held(r, ca_id, cn)
    assert _state(app, ca_id) == before


def _key_pem(key):
    from cryptography.hazmat.primitives import serialization
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _audits(app, ca_id):
    with app.app_context():
        from models import AuditLog
        return AuditLog.query.filter_by(action='ca_updated', resource_id=str(ca_id)).count()


@pytest.mark.parametrize('path', IMPORTS)
@pytest.mark.parametrize('csr', [True, False])
def test_same_certificate_with_a_key_keeps_the_hsm_key(app, auth_client, hsm_key, path, csr):
    """The very certificate again, sent with a key, changes nothing: an HSM CA keeps its HSM key."""
    cn = f'Later Same Hsm {path[8:11]} {csr} 504'
    ca_id, held, *_ = _ca(app, cn, csr=csr, key=hsm_key['key'], hsm_key_id=hsm_key['id'])
    before, audits = _state(app, ca_id), _audits(app, ca_id)
    r = auth_client.post(path, data={'pem_content': _pem(held) + _key_pem(hsm_key['key'])},
                         content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    assert get_json(r)['message'] == 'CA certificate already installed', r.data
    assert _state(app, ca_id) == before and before['hsm_key_id'] == hsm_key['id']
    assert _audits(app, ca_id) == audits


@pytest.mark.parametrize('path', IMPORTS)
def test_same_certificate_applies_only_the_labels_given(app, auth_client, path):
    cn = f'Later Same Labels {path[8:11]} 504'
    ca_id, held, key, *_ = _ca(app, cn)
    before, audits = _state(app, ca_id), _audits(app, ca_id)
    r = auth_client.post(path, data={'pem_content': _pem(held) + _key_pem(key),
                                     'name': 'Renamed 504', 'description': 'Described 504'},
                         content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    after = _state(app, ca_id)
    assert (after['descr'], after['description']) == ('Renamed 504', 'Described 504')
    assert {k: v for k, v in after.items() if k not in ('descr', 'description')} == \
        {k: v for k, v in before.items() if k not in ('descr', 'description')}
    assert _audits(app, ca_id) == audits + 1


@pytest.mark.parametrize('path', IMPORTS)
def test_same_certificate_gives_its_key_to_a_keyless_ca(app, auth_client, path):
    """A key is never replaced by the same certificate again, but joins a CA that holds none."""
    cn = f'Later Same Keyless {path[8:11]} 504'
    ca_id, held, key, *_ = _ca(app, cn, csr=False, keyless=True)
    r = auth_client.post(path, data={'pem_content': _pem(held) + _key_pem(key)},
                         content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    after = _state(app, ca_id)
    assert after['prv'] and after['serial_number'] == str(held.serial_number)


@pytest.mark.parametrize('route, csr', [('/api/v2/cas/import', False), ('/api/v2/cas/import', True),
                                        ('/api/v2/certificates/import', False), ('upload', True)])
def test_a_later_certificate_installed_meanwhile_is_seen_under_the_lock(app, auth_client, monkeypatch, route, csr):
    """The date rule is decided again on the locked row: another import that installed a later
    certificate between the first check and the lock wins, this one is refused."""
    import services.import_service as import_service
    from sqlalchemy import update
    cn = f'Later Race {route[8:11]} {csr} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=csr, held_days=200)
    meanwhile = _signed(cn, key, root, root_key, 10)
    real_lock, raced = import_service.lock_ca_row, []

    def lock_after_a_concurrent_install(row_id):
        from models import db, CA
        if row_id == ca_id and not raced:
            raced.append(row_id)
            db.session.execute(update(CA.__table__).where(CA.__table__.c.id == ca_id).values(
                crt=base64.b64encode(_pem(meanwhile).encode()).decode(),
                serial_number=str(meanwhile.serial_number)))
        return real_lock(row_id)

    monkeypatch.setattr(import_service, 'lock_ca_row', lock_after_a_concurrent_install)
    cert = _signed(cn, key, root, root_key, 100)
    r = _upload(auth_client, ca_id, cert) if route == 'upload' else _post(auth_client, route, cert)
    assert raced, 'the CA row was never locked'
    _assert_later_held(r, ca_id, cn)


@pytest.mark.parametrize('route, csr', [('/api/v2/cas/import', True), ('/api/v2/certificates/import', True),
                                        ('/api/v2/cas/import', False), ('/api/v2/certificates/import', False),
                                        ('upload', True)])
def test_a_ca_deleted_before_the_lock_is_a_409(app, auth_client, monkeypatch, route, csr):
    """Every path that installs a certificate answers a CA gone under its lock alike: a conflict, worded neutrally."""
    import services.import_service as import_service
    cn = f'Later Gone {route[8:11]} {csr} 504'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=csr, held_days=200)
    monkeypatch.setattr(import_service, 'lock_ca_row', lambda row_id: None)
    cert = _signed(cn, key, root, root_key, 10)
    r = _upload(auth_client, ca_id, cert) if route == 'upload' else _post(auth_client, route, cert)
    assert r.status_code == 409, r.data
    assert get_json(r)['message'] == 'CA was deleted during the operation'


def test_smart_import_decides_the_date_on_the_locked_row(app, auth_client, monkeypatch):
    """A CA that took a later certificate after the smart import found it is not rolled back."""
    cn = 'Later Race smart 504'
    ca_id, held, key, root, root_key = _ca(app, cn)
    older = _signed(cn, key, root, root_key, 200)
    before = _state(app, ca_id)
    from services import import_service

    def found_before_the_later_certificate(cert, scope=None):
        from models import db, CA
        return db.session.get(CA, ca_id)
    monkeypatch.setattr(import_service, 'find_pending_ca_for_certificate', found_before_the_later_certificate)
    r = auth_client.post('/api/v2/import/execute', json={'content': _pem(older), 'options': {'import_cas': True}})
    assert r.status_code == 200, r.data
    assert get_json(r)['data']['success'] is False, r.data
    assert _state(app, ca_id) == before


def test_ca_import_of_a_later_certificate_is_announced(app, auth_client, monkeypatch):
    """/cas/import announces a certificate change as /certificates/import does."""
    cn = 'Later Announce 504'
    ca_id, held, key, root, root_key = _ca(app, cn, csr=False)
    newer = _signed(cn, key, root, root_key, 1)
    from services import webhook_service
    sent = []
    monkeypatch.setattr(webhook_service, 'emit_ca_updated', lambda ca_dict, **kw: sent.append((ca_dict['id'], kw.get('changes'))))
    r = _post(auth_client, '/api/v2/cas/import', newer)
    assert r.status_code == 200, r.data
    assert _state(app, ca_id)['serial_number'] == str(newer.serial_number)
    assert [s for s in sent if s[0] == ca_id] == [(ca_id, {'certificate': 'imported'})], sent
