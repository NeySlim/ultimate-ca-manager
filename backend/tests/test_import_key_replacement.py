"""An import never gives a CA another key unless asked: the CA certificate of the same subject and
another key is refused, `replace_key=true` replaces the key and needs delete:cas when something is lost."""
import base64
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509 import ocsp

from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.conftest import get_json
from tests.test_ca_import_later_certificate import IMPORTS, _ca, _code, _signed, _state
from tests.test_smart_import_pending_ca import _csr_b64, _enc, _gen, _pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')


def _key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _send(client, path, cert, key=None, headers=None, **fields):
    pem = _pem(cert) + (_key_pem(key) if key else '')
    return client.post(path, data={'pem_content': pem, **fields}, headers=headers,
                       content_type='multipart/form-data')


def _row(app, ca_id):
    """Every column of the CA and of its CRLs, and how many CAs there are."""
    from models import CA, db
    from models.crl import CRLMetadata
    with app.app_context():
        db.session.expire_all()
        ca = db.session.get(CA, ca_id)
        return ({c.key: getattr(ca, c.key) for c in CA.__mapper__.column_attrs},
                [(r.crl_number, bytes(r.crl_der))
                 for r in CRLMetadata.query.filter_by(ca_id=ca_id).order_by(CRLMetadata.id)],
                CA.query.count())


def _last_audit(app, ca_id):
    from models import AuditLog
    with app.app_context():
        row = AuditLog.query.filter_by(action='ca_updated', resource_id=str(ca_id)).order_by(
            AuditLog.id.desc()).first()
        return row.details if row else None


def _certificate(app, model, row_id):
    import models
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(
            models.db.session.get(getattr(models, model), row_id).crt))


def _homonym(cert, key):
    """A self-signed CA certificate of *key* under the subject of *cert*, later than it."""
    from datetime import timedelta
    return (x509.CertificateBuilder().subject_name(cert.subject).issuer_name(cert.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(cert.not_valid_before_utc + timedelta(seconds=1))
            .not_valid_after(cert.not_valid_after_utc)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))


def _operator(world):
    client, _ = world.login(world.user(role='operator'))
    return client


@pytest.mark.parametrize('with_key', [True, False])
@pytest.mark.parametrize('kind', ['root', 'intermediate'])
@pytest.mark.parametrize('path', IMPORTS)
def test_a_ca_of_the_same_subject_and_another_key_is_refused(app, auth_client, create_ca, create_cert,
                                                            path, kind, with_key):
    ca = create_ca(cn=f'Key Kept {uuid.uuid4().hex[:8]}')
    if kind == 'intermediate':
        ca = create_ca(cn=f'Key Kept Sub {uuid.uuid4().hex[:8]}', type='intermediate', parentCAId=ca['id'])
    leaf = _certificate(app, 'Certificate', create_cert(ca_id=ca['id'])['id'])
    held = _certificate(app, 'CA', ca['id'])
    with app.app_context():
        from models import CA, db
        from services.crl_service import CRLService
        db.session.get(CA, ca['id']).ocsp_enabled = True
        db.session.commit()
        CRLService.generate_crl(ca['id'])
    before, audit = _row(app, ca['id']), _last_audit(app, ca['id'])
    assert before[0]['prv'] and before[1]

    key = _gen()
    r = _send(auth_client, path, _homonym(held, key), key if with_key else None)

    assert r.status_code == 409, r.data
    assert _code(r) == 'ca_key_differs' and get_json(r)['details']['ca_id'] == ca['id']
    message = get_json(r)['message']
    assert f'"{ca["descr"]}" (ID {ca["id"]})' in message and 'another key' in message
    assert 'Smart Import' in message and 'replace_key=true' in message
    assert _row(app, ca['id']) == before and _last_audit(app, ca['id']) == audit
    # What the CA signed is still answered for, under the key of its certificate
    request = ocsp.OCSPRequestBuilder().add_certificate(leaf, held, hashes.SHA1()).build()
    answer = ocsp.load_der_ocsp_response(app.test_client().post(
        '/ocsp', data=request.public_bytes(serialization.Encoding.DER),
        content_type='application/ocsp-request').data)
    assert answer.certificate_status == ocsp.OCSPCertStatus.GOOD
    held.public_key().verify(answer.signature, answer.tbs_response_bytes, padding.PKCS1v15(),
                             answer.signature_hash_algorithm)


@pytest.mark.parametrize('with_key', [True, False])
@pytest.mark.parametrize('path', IMPORTS)
def test_an_administrator_replaces_the_key_when_asked(app, auth_client, path, with_key):
    ca_id, _, _, root, root_key = _ca(app, f'Key Replaced {uuid.uuid4().hex[:8]}', csr=False)
    key = _gen()
    new = _signed(_descr(app, ca_id), key, root, root_key, 1)
    r = _send(auth_client, path, new, key if with_key else None, replace_key='true')
    assert r.status_code == 200, r.data
    after = _state(app, ca_id)
    assert after['serial_number'] == str(new.serial_number) and bool(after['prv']) is with_key
    said = 'its private key was replaced' if with_key else 'its private key was removed'
    assert said in _last_audit(app, ca_id)


def _descr(app, ca_id):
    return _state(app, ca_id)['descr']


@pytest.mark.parametrize('holds', ['software key', 'HSM key', 'certificate', 'subordinate'])
@pytest.mark.parametrize('path', IMPORTS)
def test_replacing_what_a_ca_holds_or_issued_needs_delete_cas(app, auth_client, world, path, holds):
    cn = f'Key Right {uuid.uuid4().hex[:8]}'
    provider = _hsm_key(app) if holds == 'HSM key' else None
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False, keyless=holds != 'software key',
                                      hsm_key_id=provider)
    if holds in ('certificate', 'subordinate'):
        _issued(app, ca_id, holds)
    before, key = _row(app, ca_id), _gen()
    new = _signed(cn, key, root, root_key, 1)
    r = _send(_operator(world), path, new, key, replace_key='true')
    assert r.status_code == 403, r.data
    assert 'delete:cas' in get_json(r)['message']
    assert _row(app, ca_id) == before
    # The same request without the option names the refusal, not the right
    assert _send(_operator(world), path, new, key).status_code == 409
    assert _send(auth_client, path, new, key, replace_key='true').status_code == 200


def _hsm_key(app):
    from models import db
    from models.hsm import HsmKey, HsmProvider
    with app.app_context():
        provider = HsmProvider(type='pkcs11', name=f'key-replacement-{uuid.uuid4().hex[:8]}', config='{}')
        db.session.add(provider)
        db.session.flush()
        row = HsmKey(provider_id=provider.id, key_identifier=uuid.uuid4().hex, label='k', algorithm='RSA-2048',
                     key_type='asymmetric', purpose='signing')
        db.session.add(row)
        db.session.commit()
        return row.id


def _issued(app, ca_id, kind):
    from models import CA, Certificate, db
    with app.app_context():
        refid = db.session.get(CA, ca_id).refid
        row = (Certificate(refid=str(uuid.uuid4()), descr='issued', caref=refid) if kind == 'certificate' else
               CA(refid=str(uuid.uuid4()), descr='issued', caref=refid, crt='-', serial=0))
        db.session.add(row)
        db.session.commit()


@pytest.mark.parametrize('path', IMPORTS)
def test_the_refusal_does_not_ask_the_hsm(app, auth_client, monkeypatch, path):
    """The key of the certificates decides: a module out of reach neither hides nor delays the refusal."""
    from services.hsm import HsmService
    asked = []
    monkeypatch.setattr(HsmService, 'get_public_key', lambda *a, **k: asked.append(a))
    cn = f'Key Module {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False, hsm_key_id=_hsm_key(app))
    before = _row(app, ca_id)
    r = _send(auth_client, path, _signed(cn, _gen(), root, root_key, 1))
    assert _code(r) == 'ca_key_differs', r.data
    assert not asked and _row(app, ca_id) == before


@pytest.mark.parametrize('path', IMPORTS)
def test_an_operator_replaces_a_certificate_nothing_depends_on(app, world, path):
    cn = f'Key Free {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False, keyless=True)
    new = _signed(cn, _gen(), root, root_key, 1)
    client = _operator(world)
    assert _code(_send(client, path, new)) == 'ca_key_differs'
    assert _send(client, path, new, replace_key='true').status_code == 200
    assert _state(app, ca_id)['serial_number'] == str(new.serial_number)
    assert 'now certifies another key' in _last_audit(app, ca_id)


@pytest.mark.parametrize('path', IMPORTS)
def test_an_api_key_needs_delete_cas_too(app, auth_client, world, path):
    cn = f'Key Api {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False)
    owner, _ = world.login(world.user(role='admin'))
    new, before = _signed(cn, _gen(), root, root_key, 1), _row(app, ca_id)

    def sent_with(*permissions):
        made = owner.post('/api/v2/account/apikeys', json={
            'name': uuid.uuid4().hex, 'permissions': list(permissions), 'password': 'ScopePass123!'})
        assert made.status_code == 201, made.data
        return _send(app.test_client(), path, new, headers={'X-API-Key': get_json(made)['data']['key']},
                     replace_key='true')
    assert sent_with('write:certificates', 'write:cas').status_code == 403
    assert _row(app, ca_id) == before
    assert sent_with('write:certificates', 'write:cas', 'delete:cas').status_code == 200


@pytest.mark.parametrize('path', IMPORTS)
def test_an_account_limited_to_the_ca_replaces_nothing(app, world, path):
    cn = f'Key Scope {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False)
    scoped = ['read:cas', 'read:certificates', 'write:certificates', 'delete:certificates']
    client, _ = world.login(world.user(custom_role=world.role(scoped=scoped, ca_ids=[ca_id])))
    before = _row(app, ca_id)
    r = _send(client, path, _signed(cn, _gen(), root, root_key, 1), replace_key='true')
    assert r.status_code == 403, r.data
    assert _row(app, ca_id) == before


@pytest.mark.parametrize('path', IMPORTS)
def test_an_offline_ca_keeps_its_own_refusal(app, auth_client, path):
    from models import CA, db
    cn = f'Key Offline {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False)
    with app.app_context():
        db.session.get(CA, ca_id).offline = True
        db.session.commit()
    before = _row(app, ca_id)
    r = _send(auth_client, path, _signed(cn, _gen(), root, root_key, 1), replace_key='true')
    assert r.status_code == 409 and _code(r) == 'ca_offline', r.data
    assert _row(app, ca_id) == before


@pytest.mark.parametrize('waiting', ['pending', 'renewal requested'])
@pytest.mark.parametrize('path', IMPORTS)
def test_the_ca_waiting_for_the_certificate_still_receives_it(app, auth_client, path, waiting):
    """A CA of the certificate's subject under another key does not stand in the way of the one waiting."""
    from models import CA, db
    cn = f'Key Awaited {uuid.uuid4().hex[:8]}'
    homonym, _, _, root, root_key = _ca(app, cn, csr=False)
    key, own = _gen(), f'{cn} Waiting'
    if waiting == 'pending':
        with app.app_context():
            row = CA(refid=str(uuid.uuid4()), descr=own, serial=0, crt='', prv=_enc(key), csr=_csr_b64(own, key),
                     subject=f'CN={own}', imported_from='external_csr')
            db.session.add(row)
            db.session.commit()
            target = row.id
    else:
        target, _, _, root, root_key = _ca(app, own, key=key)
    before = _row(app, homonym)
    new = _signed(cn, key, root, root_key, 1)
    r = _send(auth_client, path, new)
    assert r.status_code == 200, r.data
    assert get_json(r)['data']['id'] == target
    assert _state(app, target)['serial_number'] == str(new.serial_number)
    assert _row(app, homonym) == before


@pytest.mark.parametrize('path', IMPORTS)
def test_a_later_certificate_of_the_same_key_needs_no_option(app, auth_client, path):
    cn = f'Key Same {uuid.uuid4().hex[:8]}'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False)
    new = _signed(cn, key, root, root_key, 1)
    assert _send(auth_client, path, new).status_code == 200
    after = _state(app, ca_id)
    assert after['serial_number'] == str(new.serial_number) and after['prv']
    assert 'key' not in _last_audit(app, ca_id).split(cn)[-1]


def test_a_key_installed_meanwhile_is_seen_under_the_lock(app, monkeypatch):
    """The certificate read before the lock had the key of the file; the locked row has another one."""
    from models import CA, db
    from services import import_service
    cn = f'Key Race {uuid.uuid4().hex[:8]}'
    ca_id, _, key, root, root_key = _ca(app, cn, csr=False, keyless=True)
    other, new = _signed(cn, _gen(), root, root_key, 5), _signed(cn, key, root, root_key, 1)
    real = import_service.lock_ca_row

    def lock(row_id):
        db.session.execute(CA.__table__.update().where(CA.__table__.c.id == row_id).values(
            crt=base64.b64encode(_pem(other).encode()).decode()))
        return real(row_id)
    monkeypatch.setattr(import_service, 'lock_ca_row', lock)
    with app.app_context():
        with pytest.raises(import_service.ImportConflict) as refused:
            import_service.update_ca_from_import(db.session.get(CA, ca_id), new, _pem(new).encode(),
                                                 import_service.extract_cert_info(new))
        assert refused.value.code == 'ca_key_differs'
        db.session.rollback()


@pytest.mark.parametrize('replace_key', ['false', 'true'])
@pytest.mark.parametrize('path', IMPORTS)
def test_a_renewal_request_does_not_let_another_key_in(app, auth_client, path, replace_key):
    """A CA restored without its key, its renewal request outstanding: only a certificate of its key fits."""
    cn = f'Key Requested {uuid.uuid4().hex[:8]}'
    ca_id, _, key, root, root_key = _ca(app, cn, keyless=True)
    before, other = _row(app, ca_id), _gen()
    r = _send(auth_client, path, _signed(cn, other, root, root_key, 1), other, replace_key=replace_key)
    assert r.status_code == 400 and 'does not match' in get_json(r)['message'], r.data
    assert _row(app, ca_id) == before
    new = _signed(cn, key, root, root_key, 1)
    assert _send(auth_client, path, new, key).status_code == 200
    after = _state(app, ca_id)
    assert after['serial_number'] == str(new.serial_number) and after['prv'] and after['csr'] is None


@pytest.mark.parametrize('path', IMPORTS)
def test_the_key_of_the_renewal_request_is_accepted(app, auth_client, path):
    from models import CA, db
    cn = f'Key Renewed {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False, keyless=True)
    key = _gen()
    with app.app_context():
        db.session.get(CA, ca_id).csr = _csr_b64(cn, key)
        db.session.commit()
    new = _signed(cn, key, root, root_key, 1)
    assert _send(auth_client, path, new, key).status_code == 200
    assert _state(app, ca_id)['serial_number'] == str(new.serial_number)


@pytest.mark.parametrize('path', IMPORTS)
def test_a_self_signed_ca_is_not_its_own_issued_ca(app, world, path):
    """A root is filed under itself: that alone does not ask for delete:cas."""
    from models import CA, db
    cn = f'Key Self {uuid.uuid4().hex[:8]}'
    ca_id, _, _, root, root_key = _ca(app, cn, csr=False, keyless=True)
    with app.app_context():
        row = db.session.get(CA, ca_id)
        row.caref = row.refid
        db.session.commit()
    r = _send(_operator(world), path, _signed(cn, _gen(), root, root_key, 1), replace_key='true')
    assert r.status_code == 200, r.data
