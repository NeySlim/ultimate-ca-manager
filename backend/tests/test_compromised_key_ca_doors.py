"""A CA takes no new certificate of a key revoked as compromised, whatever brings it (RFC 5280 §5.3.1): creation on
a key of the HSM, import, bundle, OPNsense, installation, cross-certificate. What is revoked, or has to be, comes in."""
import base64
import uuid
from datetime import datetime

import pytest
from cryptography import x509

from models import CA, Certificate, RevokedSerial, User, db
from models.ca_cross_certificate import CACrossCertificate
from models.compromised_key import CompromisedKeyRecord
from models.hsm import HsmKey
from services.acme.compromised_keys import COMPROMISED_CA, COMPROMISED_KEY, PROBLEM_TYPE
from services.smart_import.importer import SmartImporter
from tests.fixtures.cross_pki import build_cross_pki, key_pem, make_cert, new_key, pem
from tests.test_issue_366_hsm_ecdsa_der import _hsm_ec_key
from utils.spki_digest import public_key_sha256

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CA_IMPORT, CERT_IMPORT = '/api/v2/cas/import', '/api/v2/certificates/import'
BOTH_IMPORTS = pytest.mark.parametrize('route', [CA_IMPORT, CERT_IMPORT], ids=['cas', 'certificates'])


@pytest.fixture
def burn(app):
    """Records the key of a private key as compromised."""
    digests = []

    def record(key):
        digest = public_key_sha256(key.public_key())
        with app.app_context():
            db.session.add(CompromisedKeyRecord(public_key_sha256=digest, source='external'))
            db.session.commit()
        digests.append(digest)
    yield record
    with app.app_context():
        CompromisedKeyRecord.query.filter(CompromisedKeyRecord.public_key_sha256.in_(digests)).delete()
        db.session.commit()


def _name(what='Door'):
    return f'{what} {uuid.uuid4().hex[:8]}'


def _import(client, cert, key=None, route=CA_IMPORT, **form):
    return client.post(route, data={'pem_content': pem(cert) + (key_pem(key) if key else ''),
                                    'import_key': 'true' if key else 'false', **form})


def _imported(client, cert, key=None):
    r = _import(client, cert, key)
    assert r.status_code == 201, r.data
    return r.get_json()['data']['id']


def _refused(r, message=COMPROMISED_CA):
    body = r.get_json()
    assert (r.status_code, body.get('type'), body['message']) == (409, PROBLEM_TYPE, message), body
    assert body['details']['code'] == 'ca_key_compromised', body


def _held(app, name):
    """The certificates the CAs of this common name hold."""
    with app.app_context():
        return [x509.load_pem_x509_certificate(base64.b64decode(ca.crt)) if ca.crt else None
                for ca in CA.query.filter(CA.subject.contains(name)).order_by(CA.id)]


def _external(client, name):
    """A CA waiting for its certificate: (id, the public key of its request)."""
    r = client.post('/api/v2/cas', json={'type': 'external', 'commonName': name, 'keyAlgo': 'EC',
                                         'keySize': 'prime256v1'})
    assert r.status_code == 201, r.data
    ca_id = r.get_json()['data']['id']
    return ca_id, x509.load_pem_x509_csr(client.get(f'/api/v2/cas/{ca_id}/csr').data)


class _Public:
    """Stands for a private key where only the public one is read."""

    def __init__(self, public):
        self.public_key = lambda: public


def _signed(csr, name, root_key):
    return make_cert(name, _Public(csr.public_key()), _name('Outside root'), root_key)


# ---- a key of the HSM ------------------------------------------------------------------------------

@pytest.mark.parametrize('kind', ['root', 'intermediate', 'external'])
def test_no_ca_is_created_on_a_compromised_key_of_the_hsm(app, auth_client, create_ca, burn, kind):
    parent = {'parentCAId': create_ca(cn=_name('Parent'))['id']} if kind == 'intermediate' else {}
    with _hsm_ec_key(app, 'EC-P256', raw=True) as (key_id, public_key, _digest):
        burn(_Public(public_key))
        name = _name('On HSM')
        r = auth_client.post('/api/v2/cas', json={'type': kind, 'commonName': name, 'hsm_key_id': key_id,
                                                  'validityYears': 2, **parent})
        body = r.get_json()
        assert (r.status_code, body.get('type'), body['message']) == (400, PROBLEM_TYPE, COMPROMISED_KEY), body
        assert _held(app, name) == []
        with app.app_context():
            assert db.session.get(HsmKey, key_id) is not None  # the key was there before: it stays


# ---- imports ---------------------------------------------------------------------------------------

@BOTH_IMPORTS
@pytest.mark.parametrize('with_key', [False, True])
def test_no_new_ca_is_imported(app, auth_client, burn, route, with_key):
    key, name = new_key(), _name()
    burn(key)
    _refused(_import(auth_client, make_cert(name, key), key if with_key else None, route))
    assert _held(app, name) == []


@BOTH_IMPORTS
def test_an_import_does_not_renew_a_ca_on_its_compromised_key(app, auth_client, burn, route):
    root, key, name = new_key(), new_key(), _name()
    first = make_cert(name, key, 'Door issuer', root, days=100)
    _imported(auth_client, first)
    burn(key)
    _refused(_import(auth_client, make_cert(name, key, 'Door issuer', root, days=200), route=route))
    assert _held(app, name) == [first]


@BOTH_IMPORTS
def test_the_key_of_the_certificate_a_ca_holds_still_comes_in(app, auth_client, burn, route):
    """Its CRL is signed with that key: nothing new is certified."""
    key, name = new_key(), _name()
    ca_id = _imported(auth_client, make_cert(name, key))
    with app.app_context():
        held = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))
    burn(key)
    assert _import(auth_client, held, key, route).status_code == 200
    with app.app_context():
        assert db.session.get(CA, ca_id).has_private_key


@BOTH_IMPORTS
def test_a_certificate_its_issuer_revoked_comes_back_revoked(app, auth_client, burn, route):
    root, key, name, root_name = new_key(), new_key(), _name(), _name('Issuer')
    root_id = _imported(auth_client, make_cert(root_name, root), root)
    cert = make_cert(name, key, root_name, root)
    burn(key)
    with app.app_context():
        db.session.add(RevokedSerial(caref=db.session.get(CA, root_id).refid, serial_number=str(cert.serial_number),
                                     revoked_at=datetime(2026, 1, 2), revoke_reason='keyCompromise',
                                     valid_to=cert.not_valid_after_utc.replace(tzinfo=None)))
        db.session.commit()
    r = _import(auth_client, cert, route=route)
    assert r.status_code == 201 and r.get_json()['data']['revoked'] is True, r.data


def test_a_bundle_leaves_it_out_and_takes_the_rest(app, burn):
    key, name, other = new_key(), _name(), _name('Sound')
    burn(key)
    with app.app_context():
        result = SmartImporter().execute(pem(make_cert(name, key)) + pem(make_cert(other, new_key())))
        said = ' '.join(result.warnings)
        assert result.success and result.cas_imported == 1, vars(result)
        assert name in said and COMPROMISED_CA in said, result.warnings
    assert _held(app, name) == [] and len(_held(app, other)) == 1


def _opnsense(auth_client, monkeypatch, *certs):
    from api.v2 import import_opnsense
    from tests.test_opnsense_import import _Session
    rows = [{'uuid': str(uuid.uuid4()), 'refid': uuid.uuid4().hex[:13], 'descr': name, 'serial': '1',
             'crt': base64.b64encode(pem(cert).encode()).decode()} for name, cert in certs]
    monkeypatch.setattr(import_opnsense, 'create_session', lambda verify_ssl=True: _Session(rows, []))
    r = auth_client.post('/api/v2/import/opnsense/import', json={
        'host': '192.168.1.254', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'verify_ssl': False, 'items': []})
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_opnsense_leaves_it_out_and_takes_the_rest(app, auth_client, monkeypatch, burn):
    key, name, other = new_key(), _name(), _name('Sound')
    burn(key)
    data = _opnsense(auth_client, monkeypatch, (name, make_cert(name, key)), (other, make_cert(other, new_key())))
    assert data['imported']['cas'] == 1 and data['skipped'] == 1, data
    assert any(name in e and COMPROMISED_CA in e for e in data['errors']), data
    assert _held(app, name) == [] and len(_held(app, other)) == 1


def test_the_opnsense_service_leaves_it_out_too(app, burn):
    from services.opnsense_import import OPNsenseImportService
    key, name = new_key(), _name()
    burn(key)
    with app.app_context():
        stats = OPNsenseImportService('192.168.1.254', 'k', 's').import_cas([{
            'refid': uuid.uuid4().hex[:13], 'descr': name, 'is_root': True, 'subject': f'CN={name}',
            'crt': base64.b64encode(pem(make_cert(name, key)).encode()).decode()}])
    assert (stats['imported'], stats['skipped'], stats['failed']) == (0, 1, 0), stats
    assert COMPROMISED_CA in ' '.join(stats['errors'])
    assert _held(app, name) == []


def test_the_ca_service_refuses_it(app, burn):
    from services.ca_service import CAService
    from services.import_service import CAKeyCompromised
    key, name = new_key(), _name()
    burn(key)
    with app.app_context(), pytest.raises(CAKeyCompromised):
        CAService.import_ca(descr=name, cert_pem=pem(make_cert(name, key)))
    assert _held(app, name) == []


# ---- the certificate of a CA whose key is here -----------------------------------------------------

def _install(client, ca_id, cert):
    return client.post(f'/api/v2/cas/{ca_id}/certificate', json={'pem_content': pem(cert)})


@pytest.mark.parametrize('door', [
    _install, lambda client, _id, cert: _import(client, cert),
    lambda client, _id, cert: _import(client, cert, route=CERT_IMPORT)], ids=['install', 'cas', 'certificates'])
@pytest.mark.parametrize('active', [False, True], ids=['pending', 'renewal'])
def test_the_certificate_of_a_request_is_refused(app, auth_client, burn, door, active):
    name, root = _name(), new_key()
    ca_id, csr = _external(auth_client, name)
    first = None
    if active:
        first = _signed(csr, name, root)
        assert _install(auth_client, ca_id, first).status_code == 200
        assert auth_client.post(f'/api/v2/cas/{ca_id}/renew-csr', json={}).status_code == 200
    burn(_Public(csr.public_key()))
    again = make_cert(name, _Public(csr.public_key()), first.issuer.rfc4514_string()[3:] if first else 'Door issuer',
                      root, days=500)
    _refused(door(auth_client, ca_id, again))
    assert _held(app, name) == [first]


def test_no_request_is_made_for_a_compromised_key(app, auth_client, burn):
    name = _name()
    ca_id, csr = _external(auth_client, name)
    assert _install(auth_client, ca_id, _signed(csr, name, new_key())).status_code == 200
    burn(_Public(csr.public_key()))
    _refused(auth_client.post(f'/api/v2/cas/{ca_id}/renew-csr', json={}))
    with app.app_context():
        assert not db.session.get(CA, ca_id).csr


# ---- cross-certificates ----------------------------------------------------------------------------

@pytest.fixture
def crossed(auth_client):
    """Two roots, A and B, and the PKI they come from."""
    pki = build_cross_pki()
    return pki, _imported(auth_client, pki.root_a, pki.key_a), _imported(auth_client, pki.root_b)


def _crosses(app, ca_id):
    with app.app_context():
        return CACrossCertificate.query.filter_by(ca_id=ca_id).count()


def _attach(client, ca_id, cert, **fields):
    return client.post(f'/api/v2/cas/{ca_id}/cross-certificates', json={'certificate': pem(cert), **fields})


@pytest.mark.parametrize('door', [
    _attach, lambda client, _id, cert: _import(client, cert), lambda client, _id, cert: _import(
        client, cert, cross_mode='attach'), lambda client, _id, cert: _import(client, cert, route=CERT_IMPORT),
], ids=['attach', 'cas', 'cas, attach', 'certificates'])
def test_no_cross_certificate_is_attached(app, auth_client, crossed, burn, door):
    pki, _a, b = crossed
    burn(pki.key_b)
    _refused(door(auth_client, b, pki.cross_b))
    assert _crosses(app, b) == 0


def test_a_bundle_and_opnsense_attach_none(app, auth_client, crossed, burn, monkeypatch):
    pki, _a, b = crossed
    burn(pki.key_b)
    with app.app_context():
        result = SmartImporter().execute(pem(pki.cross_b))
        assert COMPROMISED_CA in ' '.join(result.warnings), vars(result)
    data = _opnsense(auth_client, monkeypatch, ('B cross', pki.cross_b))
    assert COMPROMISED_CA in ' '.join(data['errors']), data
    assert _crosses(app, b) == 0


def test_a_cross_certificate_its_issuer_revoked_is_attached_revoked(app, auth_client, crossed):
    """Revoked here for a compromise, detached, attached again: the CRL of its issuer still lists it."""
    pki, _a, b = crossed
    row = _attach(auth_client, b, pki.cross_b).get_json()['data']
    url = f"/api/v2/cas/{b}/cross-certificates/{row['id']}"
    assert auth_client.post(f'{url}/revoke', json={'reason': 'keyCompromise'}).status_code == 200
    assert auth_client.delete(url).status_code == 204
    again = _attach(auth_client, b, pki.cross_b)
    assert again.status_code == 201 and again.get_json()['data']['revoked'] is True, again.data
    other = make_cert(pki.name_b, pki.key_b, pki.name_a, pki.key_a, days=90)
    _refused(_attach(auth_client, b, other))
    assert _crosses(app, b) == 1


def test_several_cross_certificates_attached_before_are_all_revoked(auth_client, crossed):
    pki, _a, b = crossed
    other = make_cert(pki.name_b, pki.key_b, pki.name_a, pki.key_a, days=90)
    rows = [_attach(auth_client, b, cert).get_json()['data']['id'] for cert in (pki.cross_b, other)]
    for row in rows:
        r = auth_client.post(f'/api/v2/cas/{b}/cross-certificates/{row}/revoke', json={'reason': 'keyCompromise'})
        assert r.status_code == 200, r.data


@pytest.mark.parametrize('repair', ['restore-primary', 'convert-to-cross'])
def test_a_repair_brings_no_certificate_of_a_compromised_key(app, auth_client, burn, repair):
    pki = build_cross_pki()
    record = _imported(auth_client, pki.cross_b)
    if repair == 'convert-to-cross':
        with app.app_context():
            db.session.add(CA(refid=str(uuid.uuid4()), descr='B', crt=base64.b64encode(pem(pki.root_b).encode()).decode(),
                              serial=0, subject=pki.root_b.subject.rfc4514_string(),
                              issuer=pki.root_b.issuer.rfc4514_string(), serial_number=str(pki.root_b.serial_number)))
            db.session.commit()
    burn(pki.key_b)
    before = _held(app, pki.name_b)
    _refused(auth_client.post(f'/api/v2/cas/{record}/{repair}', json={'certificate': pem(pki.root_b)}))
    assert _held(app, pki.name_b) == before


# ---- what must still be possible -------------------------------------------------------------------

def test_an_end_certificate_of_a_compromised_key_is_imported_and_revoked(app, auth_client, burn):
    root, key, root_name = new_key(), new_key(), _name('Issuer')
    root_id = _imported(auth_client, make_cert(root_name, root), root)
    burn(key)
    cert = make_cert(f'{uuid.uuid4().hex[:8]}.example.test', key, root_name, root, ca=False)
    r = _import(auth_client, cert, route=CERT_IMPORT)
    assert r.status_code == 201, r.data
    r = auth_client.post(f"/api/v2/certificates/{r.get_json()['data']['id']}/revoke", json={'reason': 'keyCompromise'})
    assert r.status_code == 200, r.data
    with app.app_context():
        from services.crl_service import CRLService
        assert RevokedSerial.query.filter_by(serial_number=str(cert.serial_number)).count() == 1
        assert CRLService.generate_crl(root_id, username='t') is not None


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_a_backup_that_holds_compromised_keys_is_restored(app, tmp_path, mode):
    """A CA, its cross-certificate and a certificate on such keys come back as the archive has them, and the keys
    are known."""
    from services.backup_service import BackupService
    from tests.test_backup_cross_installation import PASSWORD, Keys, _installation
    pki, leaf_key = build_cross_pki(), new_key()
    leaf = make_cert(f'{pki.tag}.example.test', leaf_key, pki.name_a, pki.key_a, ca=False)

    def fields(cert):
        return {'crt': base64.b64encode(pem(cert).encode()).decode(), 'subject': cert.subject.rfc4514_string(),
                'issuer': cert.issuer.rfc4514_string(), 'serial_number': str(cert.serial_number),
                'valid_from': cert.not_valid_before_utc.replace(tzinfo=None),
                'valid_to': cert.not_valid_after_utc.replace(tzinfo=None)}
    burnt = {'revoked': True, 'revoked_at': datetime(2026, 1, 2), 'revoke_reason': 'keyCompromise'}
    keys = Keys(tmp_path, 'restore')
    with _installation(app, f"sqlite:///{tmp_path / 'restore.db'}", keys), app.app_context():
        rows = [CA(refid='doors-a', descr='A', serial=0, **fields(pki.root_a)),
                CA(refid='doors-b', descr='B', serial=0, **fields(pki.root_b)),
                Certificate(refid='doors-leaf', descr='leaf', caref='doors-a', **fields(leaf), **burnt)]
        db.session.add_all([*rows, User(username='doors', email='doors@example.test', password_hash='x' * 32,
                                        role='admin', active=True)])
        db.session.flush()
        rows.append(CACrossCertificate(ca_id=rows[1].id, issuer_caref='doors-a', fingerprint_sha256='0' * 64,
                                       **fields(pki.cross_b), **{**burnt, 'revoke_reason': 'cACompromise'}))
        db.session.add(rows[-1])
        db.session.commit()
        CompromisedKeyRecord.query.delete()  # as archived by a release that recorded neither
        db.session.commit()
        archive = BackupService().create_backup(PASSWORD)
        for row in reversed(rows):
            db.session.delete(row)
        db.session.commit()
        BackupService().restore_backup(archive, PASSWORD, mode=mode)
        db.session.expire_all()
        back = CA.query.filter_by(refid='doors-b').one()
        assert x509.load_pem_x509_certificate(base64.b64decode(back.crt)) == pki.root_b
        assert CACrossCertificate.query.filter_by(ca_id=back.id).one().revoked is True
        assert Certificate.query.filter_by(refid='doors-leaf').one().revoked is True
        for key in (pki.key_b, leaf_key):
            assert CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).count() == 1
