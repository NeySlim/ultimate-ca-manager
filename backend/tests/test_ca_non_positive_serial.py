"""A CA certificate whose serial is zero or negative (RFC 5280 §4.1.2.2): read, flagged, reissued.

"Certificate users SHOULD be prepared to gracefully handle such certificates": the CA stays listed
and readable, its detail and the compliance check name the problem, and a root UCM holds the key
of is reissued under a positive serial with the same subject and key, the old certificate kept.
"""
import base64
import logging
import uuid
import warnings
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.utils import CryptographyDeprecationWarning
from cryptography.x509.oid import NameOID

from models import CA, AuditLog, Certificate, db
from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.fixtures.cross_pki import key_pem, make_cert, new_key, openssl_verify, pem
from utils.key_codec import store_pem_bytes


@pytest.fixture(autouse=True)
def _forget_cas(app):
    with app.app_context():
        before = {c.id for c in CA.query.all()}
        certs_before = {c.id for c in Certificate.query.all()}
    yield
    with app.app_context():
        for cert in Certificate.query.filter(~Certificate.id.in_(certs_before)).all():
            db.session.delete(cert)
        for ca in CA.query.filter(~CA.id.in_(before)).order_by(CA.id.desc()).all():
            db.session.delete(ca)
        db.session.commit()


def _der_len(n):
    if n < 0x80:
        return bytes([n])
    body = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(body)]) + body


def _tlv(tag, body):
    return bytes([tag]) + _der_len(len(body)) + body


def _children(der):
    """(tag, full TLV bytes) of the elements inside a constructed TLV."""
    i = 1
    first = der[i]
    i += 1 + (first & 0x7F if first & 0x80 else 0)
    out = []
    while i < len(der):
        start, tag = i, der[i]
        n = der[i + 1]
        i += 2
        if n & 0x80:
            k = n & 0x7F
            n, i = int.from_bytes(der[i:i + k], 'big'), i + k
        i += n
        out.append((tag, der[start:i]))
    return out


# AlgorithmIdentifier DER of the legacy signatures cryptography no longer produces
SHA1_ALGORITHMS = {
    'ec': bytes.fromhex('300906072a8648ce3d0401'),  # ecdsa-with-SHA1
    'rsa': bytes.fromhex('300d06092a864886f70d0101050500'),  # sha1WithRSAEncryption
}


def with_serial(cert, key, serial_bytes, *, sha1=False):
    """*cert* with its serial INTEGER replaced by *serial_bytes* (two's complement) and signed
    again, with SHA-256 or, when *sha1*, with SHA-1 under the matching AlgorithmIdentifier."""
    der = cert.public_bytes(serialization.Encoding.DER)
    (_, tbs), (_, sig_alg), _sig = _children(der)
    parts = _children(tbs)
    at = 1 if parts[0][0] == 0xA0 else 0
    parts[at] = (0x02, _tlv(0x02, serial_bytes))
    kind = 'rsa' if isinstance(key, rsa.RSAPrivateKey) else 'ec'
    if sha1:
        sig_alg = SHA1_ALGORITHMS[kind]
        parts[at + 1] = (0x30, sig_alg)
    new_tbs = _tlv(0x30, b''.join(p for _, p in parts))
    digest = hashes.SHA1() if sha1 else hashes.SHA256()
    signature = (key.sign(new_tbs, padding.PKCS1v15(), digest) if kind == 'rsa'
                 else key.sign(new_tbs, ec.ECDSA(digest)))
    return _tlv(0x30, new_tbs + sig_alg + _tlv(0x03, b'\x00' + signature))


SERIALS = {'zero': b'\x00', 'negative': b'\x80\x01'}


def _quiet_load(der):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', CryptographyDeprecationWarning)
        return x509.load_der_x509_certificate(der)


def _root(tag, serial='zero', *, key=None, with_key=True, days=365, sha1=False):
    key = key or new_key()
    cn = f'Serial {tag} {uuid.uuid4().hex[:6]}'
    der = with_serial(make_cert(cn, key, days=days), key, SERIALS[serial], sha1=sha1)
    return cn, key, der


def _store(app, cn, der, key=None, *, caref=None, issuer=None):
    cert = _quiet_load(der)
    pem_bytes = cert.public_bytes(serialization.Encoding.PEM)
    with app.app_context():
        ca = CA(refid=str(uuid.uuid4()), descr=cn, crt=base64.b64encode(pem_bytes).decode(),
                prv=store_pem_bytes(key_pem(key).encode()) if key is not None else None,
                subject=cert.subject.rfc4514_string(), issuer=issuer or cert.issuer.rfc4514_string(),
                serial_number=str(cert.serial_number), caref=caref,
                ski=cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
                .value.key_identifier.hex(':').upper(),
                valid_from=cert.not_valid_before_utc.replace(tzinfo=None),
                valid_to=cert.not_valid_after_utc.replace(tzinfo=None), imported_from='manual')
        db.session.add(ca)
        db.session.commit()
        return ca.id, ca.refid


def _listed(auth_client, ca_id):
    r = auth_client.get('/api/v2/cas')
    assert r.status_code == 200, r.get_json()
    return next(c for c in r.get_json()['data'] if c['id'] == ca_id)


@pytest.mark.parametrize('serial', sorted(SERIALS))
def test_list_detail_and_compliance_flag_the_serial(app, auth_client, serial):
    cn, key, der = _root('flag', serial)
    ca_id, _ = _store(app, cn, der, key)
    listed = _listed(auth_client, ca_id)
    assert listed['serial_non_positive'] is True
    assert listed['certificate_readable'] is True
    r = auth_client.get(f'/api/v2/cas/{ca_id}')
    assert r.status_code == 200, r.get_json()
    issue = r.get_json()['data']['conformity_issues'][0]
    assert issue['code'] == 'serial_non_positive'
    assert issue['reference'] == 'RFC 5280 §4.1.2.2'
    assert issue['action'] == 'reissue_same_key'
    r = auth_client.get('/api/v2/system/compliance-preflight?profile=anssi')
    assert r.status_code == 200, r.get_json()
    finding = next(f for f in r.get_json()['data']['findings'] if f['id'] == 'ca.serial_positive')
    assert any(f'#{ca_id}' in example for example in finding['examples'])


def test_a_conforming_ca_carries_no_issue(app, auth_client):
    key = new_key()
    cn = f'Serial positive {uuid.uuid4().hex[:6]}'
    ca_id, _ = _store(app, cn, make_cert(cn, key).public_bytes(serialization.Encoding.DER), key)
    listed = _listed(auth_client, ca_id)
    assert listed['serial_non_positive'] is False
    assert listed['conformity_issues'] == []


def test_an_intermediate_points_to_its_parent(app, auth_client):
    root_key, int_key = new_key(), new_key()
    root_cn = f'Serial parent {uuid.uuid4().hex[:6]}'
    root = make_cert(root_cn, root_key)
    _, root_ref = _store(app, root_cn, root.public_bytes(serialization.Encoding.DER), root_key)
    int_cn = f'Serial child {uuid.uuid4().hex[:6]}'
    der = with_serial(make_cert(int_cn, int_key, root_cn, root_key), root_key, SERIALS['zero'])
    int_id, _ = _store(app, int_cn, der, int_key, caref=root_ref)
    issue = _listed(auth_client, int_id)['conformity_issues'][0]
    assert issue['action'] == 'reissue_by_parent'
    r = auth_client.post(f'/api/v2/cas/{int_id}/reissue-same-key', json={})
    assert r.status_code == 409, r.get_json()
    assert 'parent' in r.get_json()['message'].lower()


def test_the_journal_says_it_once_per_ca(app, auth_client, caplog):
    first, second = _root('journal a'), _root('journal b', 'negative')
    ids = [_store(app, cn, der, key)[0] for cn, key, der in (first, second)]
    caplog.set_level(logging.WARNING)
    for _ in range(3):
        assert auth_client.get('/api/v2/cas').status_code == 200
        for ca_id in ids:
            assert auth_client.get(f'/api/v2/cas/{ca_id}').status_code == 200
    for ca_id in ids:
        lines = [r for r in caplog.records if 'RFC 5280' in r.getMessage() and f'#{ca_id})' in r.getMessage()]
        assert len(lines) == 1, [r.getMessage() for r in lines]


def test_cryptography_does_not_warn_once_the_filter_is_in(app):
    from utils.ca_serial import quiet_serial_warnings
    _, _, der = _root('quiet')
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter('always')
        quiet_serial_warnings()
        assert x509.load_der_x509_certificate(der).serial_number == 0
    assert not [w for w in seen if issubclass(w.category, CryptographyDeprecationWarning)]


def _refusing_loader(bad_der):
    real_pem, real_der = x509.load_pem_x509_certificate, x509.load_der_x509_certificate

    def as_der(data):
        data = data.encode() if isinstance(data, str) else bytes(data)
        if b'-----BEGIN' not in data:
            return data
        body = b''.join(line for line in data.strip().splitlines() if not line.startswith(b'-----'))
        return base64.b64decode(body)

    def load_pem(data, *args, **kwargs):
        if as_der(data) == bad_der:
            raise ValueError('error parsing asn1 value: invalid serial number')
        return real_pem(data, *args, **kwargs)

    def load_der(data, *args, **kwargs):
        if bytes(data) == bad_der:
            raise ValueError('error parsing asn1 value: invalid serial number')
        return real_der(data, *args, **kwargs)
    return load_pem, load_der


def test_a_future_refusal_keeps_the_ca_listed_and_marked(app, auth_client):
    cn, key, der = _root('refused', 'negative')
    ca_id, _ = _store(app, cn, der, key)
    load_pem, load_der = _refusing_loader(der)
    with mock.patch.object(x509, 'load_pem_x509_certificate', load_pem), \
            mock.patch.object(x509, 'load_der_x509_certificate', load_der):
        listed = _listed(auth_client, ca_id)
        r = auth_client.get(f'/api/v2/cas/{ca_id}')
        preflight = auth_client.get('/api/v2/system/compliance-preflight?profile=anssi')
        reissue = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert listed['certificate_readable'] is False
    assert listed['serial_non_positive'] is True
    assert listed['subject'] and listed['valid_to']
    assert r.status_code == 200, r.get_json()
    detail = r.get_json()['data']
    assert detail['certificate_readable'] is False
    assert {i['code'] for i in detail['conformity_issues']} == {'serial_non_positive', 'certificate_unreadable'}
    # UCM cannot sign what it cannot read: no same-key reissue offered
    assert all(i['action'] is None for i in detail['conformity_issues'])
    assert all(i['action'] is None for i in listed['conformity_issues'])
    assert preflight.status_code == 200
    assert reissue.status_code == 409, reissue.get_json()


def _leaf_under(root_cn, root_key):
    return make_cert(f'leaf-{uuid.uuid4().hex[:6]}.example', new_key(), root_cn, root_key, ca=False, days=30)


def test_reissue_keeps_subject_and_key_under_a_positive_serial(app, auth_client):
    cn, key, der = _root('reissue', 'negative')
    ca_id, refid = _store(app, cn, der, key)
    old = _quiet_load(der)
    leaf = _leaf_under(cn, key)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        new = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
        assert new.serial_number > 0 and int(ca.serial_number) == new.serial_number
        assert new.subject == old.subject and new.issuer == old.subject
        assert new.public_key().public_bytes(serialization.Encoding.DER,
                                              serialization.PublicFormat.SubjectPublicKeyInfo) == \
            old.public_key().public_bytes(serialization.Encoding.DER,
                                          serialization.PublicFormat.SubjectPublicKeyInfo)
        ski = new.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
        assert ski == old.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
        assert [e.oid for e in new.extensions] == [e.oid for e in old.extensions]
        assert new.not_valid_after_utc == old.not_valid_after_utc
        new_root = pem(new)
        audit = AuditLog.query.filter_by(action='ca_reissued_same_key', resource_id=str(ca_id)).all()
        assert audit and audit[-1].success
    ok, output = openssl_verify(leaf, [new_root])
    assert ok, output
    detail = auth_client.get(f'/api/v2/cas/{ca_id}').get_json()['data']
    assert detail['serial_non_positive'] is False and detail['conformity_issues'] == []
    kept = detail['previous_certificates']
    assert len(kept) == 1 and int(kept[0]['serial_number']) == old.serial_number
    got = auth_client.get(f'/api/v2/cas/{ca_id}/previous-certificates/{kept[0]["id"]}')
    assert got.status_code == 200
    assert x509.load_pem_x509_certificate(got.data).fingerprint(hashes.SHA256()) == old.fingerprint(hashes.SHA256())


def test_reissue_takes_a_chosen_validity(app, auth_client):
    cn, key, der = _root('days', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={'validity_days': 3650})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        new = x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))
    left = new.not_valid_after_utc - datetime.now(timezone.utc)
    assert timedelta(days=3649) < left <= timedelta(days=3650)


@pytest.mark.parametrize('days', [0, -3, 'x', True])
def test_reissue_refuses_an_unusable_validity(app, auth_client, days):
    cn, key, der = _root('bad days', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={'validity_days': days})
    assert r.status_code == 400, r.get_json()


def test_reissue_refuses_a_conforming_ca(app, auth_client):
    key = new_key()
    cn = f'Serial fine {uuid.uuid4().hex[:6]}'
    ca_id, _ = _store(app, cn, make_cert(cn, key).public_bytes(serialization.Encoding.DER), key)
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert r.status_code == 409, r.get_json()
    with app.app_context():
        assert not AuditLog.query.filter_by(action='ca_reissued_same_key', resource_id=str(ca_id)).all()


def test_reissue_refuses_a_ca_without_its_key(app, auth_client):
    cn, _key, der = _root('keyless', 'zero')
    ca_id, _ = _store(app, cn, der, None)
    assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 409


def test_reissue_needs_write_cas(app, viewer_client):
    cn, key, der = _root('viewer', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    assert viewer_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 403
    with app.app_context():
        assert db.session.get(CA, ca_id).serial_number == '0'


def _leaf_citing_serial(root_cn, root_key, old):
    """A leaf whose AKI names its issuer by issuer name and serial (authorityCertSerialNumber)."""
    now = datetime.now(timezone.utc)
    leaf_key = new_key()
    ski = old.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.key_identifier
    aki = x509.AuthorityKeyIdentifier(ski, [x509.DirectoryName(old.subject)], old.serial_number)
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'aki.example')]))
            .issuer_name(old.subject).public_key(leaf_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(aki, critical=False)
            .sign(root_key, hashes.SHA256()))


def test_issued_certificates_citing_the_old_serial_are_announced(app, auth_client):
    cn, key, der = _root('aki', 'zero')
    ca_id, refid = _store(app, cn, der, key)
    old = _quiet_load(der)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', CryptographyDeprecationWarning)
        leaf = _leaf_citing_serial(cn, key, old)
    with app.app_context():
        db.session.add(Certificate(refid=str(uuid.uuid4()), descr='aki leaf', caref=refid,
                                   crt=base64.b64encode(pem(leaf).encode()).decode(),
                                   serial_number=str(leaf.serial_number), subject='CN=aki.example'))
        db.session.commit()
    preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key')
    assert preview.status_code == 200, preview.get_json()
    data = preview.get_json()['data']
    assert data['eligible'] is True and data['aki_serial_bound'] == 1
    assert [(i['kind'], i['name']) for i in data['aki_serial_bound_items']] == [('certificate', 'aki.example')]
    assert auth_client.get(f"/api/v2/certificates/{data['aki_serial_bound_items'][0]['id']}").status_code == 200
    refused = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert refused.status_code == 409 and refused.get_json()['message']
    assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key',
                            json={'acknowledge_aki': True}).status_code == 200


def _bound_root(app, tag, leaves):
    cn, key, der = _root(tag, 'zero')
    ca_id, refid = _store(app, cn, der, key)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', CryptographyDeprecationWarning)
        certs = [_leaf_citing_serial(cn, key, _quiet_load(der)) for _ in range(leaves)]
    with app.app_context():
        for leaf in certs:
            db.session.add(Certificate(refid=str(uuid.uuid4()), descr='aki leaf', caref=refid,
                                       crt=base64.b64encode(pem(leaf).encode()).decode(),
                                       serial_number=str(leaf.serial_number), subject='CN=aki.example'))
        db.session.commit()
    return ca_id


def test_the_named_certificates_are_bounded_not_their_count(app, auth_client, monkeypatch):
    from services.ca import serial_reissue
    monkeypatch.setattr(serial_reissue, 'BOUND_NAMED', 2)
    data = auth_client.get(f"/api/v2/cas/{_bound_root(app, 'aki cap', 3)}/reissue-same-key").get_json()['data']
    assert data['aki_serial_bound'] == 3 and len(data['aki_serial_bound_items']) == 2


@pytest.mark.parametrize('permissions, named', [(['write:cas'], 0), (['write:cas', 'read:certificates'], 1)])
def test_certificates_are_named_only_to_who_reads_them(app, auth_client, permissions, named):
    ca_id = _bound_root(app, 'aki rights', 1)
    from auth.unified import AuthManager
    from models import User
    with app.app_context():
        admin = User.query.filter_by(role='admin').first()
        key = AuthManager().create_api_key(admin.id, f'aki-{uuid.uuid4().hex[:6]}', permissions)['key']
    answer = app.test_client().get(f'/api/v2/cas/{ca_id}/reissue-same-key',
                                   headers={'X-API-Key': key})
    assert answer.status_code == 200, answer.get_json()
    data = answer.get_json()['data']
    assert data['aki_serial_bound'] == 1 and len(data['aki_serial_bound_items']) == named


def test_certificates_are_named_within_the_ca_scope_of_the_reader(app, world):  # noqa: F811
    from auth.unified import AuthManager
    from tests.ca_scope_scene import KeyClient
    ca_id, other = _bound_root(app, 'aki scope', 1), world.ca()
    for scope, named in ((ca_id, 1), (other, 0)):
        user = world.user(custom_role=world.role(
            permissions=['write:cas'], scoped=['read:certificates'], ca_ids=[scope]))
        with app.app_context():
            key = AuthManager().create_api_key(user, 'aki scope', ['write:cas', 'read:certificates'])['key']
        answer = KeyClient(app, key).get(f'/api/v2/cas/{ca_id}/reissue-same-key')
        assert answer.status_code == 200, answer.get_json()
        data = answer.get_json()['data']
        assert data['aki_serial_bound'] == 1 and len(data['aki_serial_bound_items']) == named


@pytest.mark.parametrize('serial, shown', [
    (b'\x10', '10'), (b'\x12\x34', '12:34'), (b'\x10\x00\x01', '10:00:01'), (b'\x00', '00'), (b'\x80', '-80'), (b'\x0a\xbc', '0A:BC')])
def test_the_ca_detail_shows_the_serial_of_its_certificate(app, auth_client, monkeypatch, serial, shown):
    monkeypatch.setitem(SERIALS, 'shown', serial)
    cn, key, der = _root('shown', 'shown')
    ca_id, _ = _store(app, cn, der, key)
    assert auth_client.get(f'/api/v2/cas/{ca_id}').get_json()['data']['serial_number'] == shown


def test_the_aki_names_its_issuer_and_a_zero_serial(app, auth_client):
    """#527: the detail and the decoder give the three fields of the AKI, the serial 0 included."""
    cn, key, der = _root('aki shown', 'zero')
    ca_id, refid = _store(app, cn, der, key)
    old = _quiet_load(der)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', CryptographyDeprecationWarning)
        leaf = _leaf_citing_serial(cn, key, old)
    ski = old.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.key_identifier.hex(':').upper()
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='aki shown', caref=refid,
                          crt=base64.b64encode(pem(leaf).encode()).decode(),
                          serial_number=str(leaf.serial_number), subject='CN=aki.example')
        db.session.add(row)
        db.session.commit()
        cert_id = row.id
    detail = auth_client.get(f'/api/v2/certificates/{cert_id}').get_json()['data']['extensions']
    assert detail['authority_key_identifier'] == {
        'critical': False, 'key_id': ski, 'serial': '0', 'issuer': [{'type': 'DirName', 'value': f'CN={cn}'}]}
    decoded = auth_client.post('/api/v2/tools/decode-cert', json={'pem': pem(leaf)}).get_json()['data']['extensions']
    assert decoded['authority_key_identifier'] == ski
    assert decoded['authority_cert_issuer'] == [f'DirName:CN={cn}']
    assert decoded['authority_cert_serial_number'] == '0'


@pytest.mark.parametrize('issuer, serial, expected', [
    (None, None, {'key_id': '0A:0B'}),
    ([x509.DNSName('ca.example'), x509.RegisteredID(x509.ObjectIdentifier('1.2.3'))], 171,
     {'key_id': '0A:0B', 'serial': 'AB',
      'issuer': [{'type': 'DNS', 'value': 'ca.example'}, {'type': 'RegisteredID', 'value': '1.2.3'}]}),
])
def test_an_aki_gives_only_the_fields_it_carries(issuer, serial, expected):
    from utils.cert_extensions import aki_fields
    assert aki_fields(x509.AuthorityKeyIdentifier(b'\x0a\x0b', issuer, serial)) == expected


def test_preview_of_a_clean_root(app, auth_client):
    cn, key, der = _root('preview', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    data = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
    assert data['eligible'] is True and data['aki_serial_bound'] == 0 and data['aki_serial_bound_items'] == []
    assert data['old_serial'] == '0'


def test_deleting_a_reissued_ca_drops_its_previous_certificates(app, auth_client):
    from models.ca_previous_certificate import CAPreviousCertificate
    cn, key, der = _root('deleted', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 200
    r = auth_client.delete(f'/api/v2/cas/{ca_id}')
    assert r.status_code in (200, 204), r.get_json()
    with app.app_context():
        assert CAPreviousCertificate.query.filter_by(ca_id=ca_id).count() == 0


def _reissued(app, ca_id):
    with app.app_context():
        return x509.load_pem_x509_certificate(base64.b64decode(db.session.get(CA, ca_id).crt))


@pytest.mark.parametrize('kind', ['ec', 'rsa'])
def test_a_sha1_root_is_reissued_under_sha256(app, auth_client, kind):
    cn, key, der = _root(f'sha1 {kind}', 'zero', key=new_key(kind), sha1=True)
    assert _quiet_load(der).signature_hash_algorithm.name == 'sha1'
    ca_id, _ = _store(app, cn, der, key)
    preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
    assert preview['eligible'] is True and preview['signature_hash'] == 'sha256'
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert r.status_code == 200, r.get_json()
    new = _reissued(app, ca_id)
    assert new.signature_hash_algorithm.name == 'sha256'
    new.verify_directly_issued_by(new)


def _policy(app, ca_id, rules):
    from models import CertificatePolicy
    with app.app_context():
        pol = CertificatePolicy(name=f'serial-{uuid.uuid4().hex[:8]}', policy_type='issuance', ca_id=ca_id,
                                requires_approval=False, min_approvers=1, is_active=True, priority=100)
        pol.set_rules(rules)
        db.session.add(pol)
        db.session.commit()
        return pol.id


def _drop_policy(app, pid):
    from models import CertificatePolicy
    with app.app_context():
        CertificatePolicy.query.filter_by(id=pid).delete()
        db.session.commit()


def test_a_policy_digest_is_taken_by_the_reissue(app, auth_client):
    cn, key, der = _root('sha384', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    pid = _policy(app, None, {'allowed_digests': ['sha384']})
    try:
        preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
        assert preview['signature_hash'] == 'sha384'
        r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
        assert r.status_code == 200, r.get_json()
    finally:
        _drop_policy(app, pid)
    assert _reissued(app, ca_id).signature_hash_algorithm.name == 'sha384'


def test_reissue_refuses_a_key_that_is_not_the_certificate_s(app, auth_client):
    from models.ca_previous_certificate import CAPreviousCertificate
    cn, _key, der = _root('mismatch', 'zero')
    ca_id, _ = _store(app, cn, der, new_key())
    with app.app_context():
        before = db.session.get(CA, ca_id).crt
    preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
    assert preview['eligible'] is False and 'key' in preview['reason']
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert r.status_code == 409, r.get_json()
    with app.app_context():
        assert db.session.get(CA, ca_id).crt == before
        assert CAPreviousCertificate.query.filter_by(ca_id=ca_id).count() == 0


def test_an_already_recorded_certificate_answers_409(app, auth_client):
    """The unique fingerprint fires at the flush of the swap, which must still answer 409."""
    import hashlib
    from models.ca_previous_certificate import CAPreviousCertificate
    cn, key, der = _root('recorded', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    with app.app_context():
        before = db.session.get(CA, ca_id).crt
        db.session.add(CAPreviousCertificate(ca_id=ca_id, crt=before, serial_number='0',
                                             fingerprint_sha256=hashlib.sha256(der).hexdigest()))
        db.session.commit()
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={})
    assert r.status_code == 409, r.get_json()
    with app.app_context():
        assert db.session.get(CA, ca_id).crt == before
        assert CAPreviousCertificate.query.filter_by(ca_id=ca_id).count() == 1
        assert not AuditLog.query.filter_by(action='ca_reissued_same_key', resource_id=str(ca_id)).all()


def test_the_preview_counts_the_remaining_days_as_the_reissue_does(app, auth_client):
    """101 days minus a few seconds: the POST rounds up to 101, so the preview must refuse too."""
    cn, key, der = _root('edge', 'zero', days=101)
    ca_id, _ = _store(app, cn, der, key)
    pid = _policy(app, None, {'max_validity_days': 100})
    try:
        preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
        refused = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 400
        assert (preview['remaining_validity_refused'] is not None) == refused
        assert refused
    finally:
        _drop_policy(app, pid)


def test_the_preview_of_an_expired_root_asks_for_a_validity(app, auth_client):
    cn, key, der = _root('expired', 'zero', days=-1)
    ca_id, _ = _store(app, cn, der, key)
    preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
    assert preview['eligible']
    assert 'expired' in (preview['remaining_validity_refused'] or '')
    assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 409


def test_a_policy_scoped_to_the_root_binds_its_leaves_not_its_reissue(app, auth_client):
    """As at a root creation: a policy scoped to this CA governs what it signs."""
    cn, key, der = _root('scoped', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    pid = _policy(app, ca_id, {'max_validity_days': 100, 'allowed_digests': ['sha512']})
    try:
        preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
        assert preview['eligible'] and preview['remaining_validity_refused'] is None
        assert preview['signature_hash'] != 'sha512'
        r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={'validity_days': 3650})
        assert r.status_code == 200, r.get_json()
    finally:
        _drop_policy(app, pid)


def test_a_validity_beyond_the_policy_cap_is_refused(app, auth_client):
    cn, key, der = _root('cap', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    pid = _policy(app, None, {'max_validity_days': 100})
    try:
        preview = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
        assert preview['eligible'] and '100' in (preview['remaining_validity_refused'] or '')
        r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={'validity_days': 3650})
        assert r.status_code == 400, r.get_json()
        assert '100' in r.get_json()['message']
        with app.app_context():
            assert db.session.get(CA, ca_id).serial_number == '0'
        assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key',
                                json={'validity_days': 90}).status_code == 200
    finally:
        _drop_policy(app, pid)


def test_a_validity_beyond_the_profile_horizon_is_refused(app, auth_client):
    cn, key, der = _root('horizon', 'zero', key=new_key('rsa'))
    ca_id, _ = _store(app, cn, der, key)
    with app.app_context():
        db.session.get(CA, ca_id).compliance_profile = 'anssi'
        db.session.commit()
    r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={'validity_days': 3650})
    assert r.status_code == 400, r.get_json()
    assert '2030-12-31' in r.get_json()['message']
    with app.app_context():
        assert db.session.get(CA, ca_id).serial_number == '0'
    assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 200


def test_cross_certificates_citing_the_old_serial_are_counted(app, auth_client):
    from models.ca_cross_certificate import CACrossCertificate
    cn, key, der = _root('aki cross', 'zero')
    ca_id, refid = _store(app, cn, der, key)
    other_key = new_key()
    other_cn = f'Serial cross subject {uuid.uuid4().hex[:6]}'
    other_id, _ = _store(app, other_cn, make_cert(other_cn, other_key).public_bytes(serialization.Encoding.DER),
                         other_key)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', CryptographyDeprecationWarning)
        cross = _leaf_citing_serial(cn, key, _quiet_load(der))
    with app.app_context():
        db.session.add(CACrossCertificate(ca_id=other_id, issuer_caref=refid,
                                          crt=base64.b64encode(pem(cross).encode()).decode(),
                                          fingerprint_sha256=cross.fingerprint(hashes.SHA256()).hex()))
        db.session.commit()
    data = auth_client.get(f'/api/v2/cas/{ca_id}/reissue-same-key').get_json()['data']
    assert data['aki_serial_bound'] == 1
    # A cross-certificate is found on the CA it certifies
    assert data['aki_serial_bound_items'] == [{'kind': 'cross_certificate', 'id': other_id, 'name': other_cn}]
    assert auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={}).status_code == 409


def test_reissue_bounds_the_end_at_its_own_clock(app, auth_client):
    """Days accepted at the route's clock that reach 9999-12-31T23:59:59Z at the signature's: a 400
    naming the bound, never an OverflowError in a 500 (#497)."""
    from unittest import mock
    from utils.datetime_utils import utc_now
    from utils.validity import NO_EXPIRY_TEXT, seconds_before_no_expiry
    cn, key, der = _root('late clock', 'zero')
    ca_id, _ = _store(app, cn, der, key)
    days = (seconds_before_no_expiry() - 1) // 86400
    with mock.patch('services.ca.serial_reissue.utc_now', lambda: utc_now() + timedelta(days=2)):
        r = auth_client.post(f'/api/v2/cas/{ca_id}/reissue-same-key', json={'validity_days': days})
    assert r.status_code == 400 and NO_EXPIRY_TEXT in r.get_json()['message'], r.get_json()
