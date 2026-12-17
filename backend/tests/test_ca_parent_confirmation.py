"""A CA whose parent's signature cannot be checked here is linked to it only on an explicit
confirmation: proposed at import, confirmed or withdrawn through one audited route.
Runs on PostgreSQL too through UCM_TEST_APP_PG_URL."""
import base64
import datetime as dt
import itertools
import json
import uuid

import pytest
from asn1crypto import core
from asn1crypto import x509 as ax
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from models import CA, db
from models.audit_log import AuditLog
from tests.conftest import get_json
from tests.test_tolerant_foreign_algorithms import KEYS, _der_len, _seq, _spki
from utils import cert_issuer

ROUTE = '/api/v2/cas/{}/parent-confirmation'
GOST = 'GOST2012-256'
REASON = f'signature not verifiable here: {GOST}'


# ---------------------------------------------------------------- builders

_SECONDS = itertools.count()


def _later():
    """2026-01-01 moved on one second per call: each certificate built is later than the one before,
    as a renewal is (only a strictly later notBefore replaces the certificate a CA holds, #504)."""
    return dt.datetime(2026, 1, 1) + dt.timedelta(seconds=next(_SECONDS))


def _gost_pem(cn, issuer_cn=None, serial=1, ski=None, aki=None, key=None):
    """A CA certificate signed by a GOST key; a root holds one, which pyca cannot load, so no
    signature by it can be checked here."""
    key_alg, _, sig_alg = KEYS['gost']
    if issuer_cn:
        # A subordinate holds a key of its own pyca reads; only its issuer's GOST key is unreadable
        spki = core.Sequence.load((key or rsa.generate_private_key(65537, 2048)).public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))
    else:
        spki = _spki(key_alg, uuid.uuid4().bytes * 4)  # a key of its own: two sharing one are cross-certificates
    utc = dt.timezone.utc
    validity = _seq(core.UTCTime(_later().replace(tzinfo=utc)),
                    core.UTCTime(dt.datetime(2046, 1, 1, tzinfo=utc)))
    exts = [{'extn_id': 'basic_constraints', 'critical': True, 'extn_value': {'ca': True}}]
    if ski:
        exts.append({'extn_id': 'key_identifier', 'critical': False, 'extn_value': ski})
    if aki:
        exts.append({'extn_id': 'authority_key_identifier', 'critical': False,
                     'extn_value': {'key_identifier': aki}})
    encoded = ax.Extensions(exts).dump()
    body = b'\xa0\x03\x02\x01\x02' + b''.join(i.dump() for i in (
        core.Integer(serial), sig_alg, ax.Name.build({'common_name': issuer_cn or cn}), validity,
        ax.Name.build({'common_name': cn}), spki))
    body += b'\xa3' + _der_len(encoded) + encoded
    der = _seq(core.Sequence(contents=body), sig_alg, core.OctetBitString(b'\x99' * 64)).dump()
    return x509.load_der_x509_certificate(der).public_bytes(serialization.Encoding.PEM).decode()


def _rsa_pem(cn, key, issuer_cn=None, signer=None, serial=1, not_before=None):
    name = lambda v: x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, v)])  # noqa: E731
    cert = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name(issuer_cn or cn))
            .public_key(key.public_key()).serial_number(serial)
            .not_valid_before(not_before or _later()).not_valid_after(dt.datetime(2036, 1, 1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(signer or key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _import(auth_client, pem, route='/api/v2/cas/import', **form):
    r = auth_client.post(route, data={'pem_content': pem, **form}, content_type='multipart/form-data')
    assert r.status_code in (200, 201), r.data
    return get_json(r)['data']


@pytest.fixture
def made(app):
    """Ids of the CAs a test stored, deleted after it (children first)."""
    ids = []
    yield ids
    with app.app_context():
        for ca_id in sorted(ids, reverse=True):
            CA.query.filter_by(id=ca_id).delete()
        db.session.commit()


def _tag():
    return uuid.uuid4().hex[:8]


def _serial():
    return uuid.uuid4().int >> 66


@pytest.fixture
def gost_pair(auth_client, made):
    """A GOST root and a CA under it whose issuer DN differs only by case (equal under RFC 5280)."""
    tag, ski = _tag(), uuid.uuid4().bytes
    root = _import(auth_client, _gost_pem(f'Gost Root {tag}', serial=_serial(), ski=ski))
    made.append(root['id'])
    child = _import(auth_client, _gost_pem(f'Gost Child {tag}', issuer_cn=f'GOST ROOT {tag}',
                                           serial=_serial(), aki=ski))
    made.append(child['id'])
    return root, child


def _confirm(client, child_id, parent_id, confirm=True):
    body = {'parent_id': parent_id}
    if confirm is not None:
        body['confirm'] = confirm
    return client.post(ROUTE.format(child_id), json=body)


def _audits(app, action, ca_id):
    with app.app_context():
        return AuditLog.query.filter_by(action=action, resource_type='ca', resource_id=str(ca_id)).count()


# ------------------------------------------------- the three-valued verdict

def test_the_verdict_tells_verified_invalid_and_unverifiable_apart():
    key, other = rsa.generate_private_key(65537, 2048), rsa.generate_private_key(65537, 2048)
    parent = x509.load_pem_x509_certificate(_rsa_pem('V Root', key).encode())
    good = x509.load_pem_x509_certificate(_rsa_pem('V Child', other, 'V Root', key).encode())
    bad = x509.load_pem_x509_certificate(_rsa_pem('V Child', other, 'V Root', other).encode())
    gost_root = x509.load_pem_x509_certificate(_gost_pem('G Root').encode())
    gost_child = x509.load_pem_x509_certificate(_gost_pem('G Child', 'G Root').encode())
    assert cert_issuer.signature_verdict(good, parent) == (cert_issuer.VERIFIED, None)
    assert cert_issuer.signature_verdict(bad, parent) == (cert_issuer.INVALID, None)
    assert cert_issuer.signature_verdict(gost_child, gost_root) == (cert_issuer.UNVERIFIABLE, GOST)


# ------------------------------------------------- import: every path says it

def test_cas_import_leaves_it_unlinked_and_names_the_candidate(gost_pair):
    root, child = gost_pair
    assert child['caref'] is None
    assert child['parent_candidate'] == {'id': root['id'], 'name': root['name'],
                                         'algorithm': GOST, 'reason': REASON}
    assert child['parent_confirmed_by'] is None and child['parent_confirmed_at'] is None


def test_certificates_import_names_the_candidate(auth_client, made):
    tag, ski = _tag(), uuid.uuid4().bytes
    root = _import(auth_client, _gost_pem(f'Gost CR {tag}', serial=_serial(), ski=ski), '/api/v2/certificates/import')
    made.append(root['id'])
    child = _import(auth_client, _gost_pem(f'Gost CC {tag}', f'Gost CR {tag}', serial=_serial(), aki=ski),
                    '/api/v2/certificates/import')
    made.append(child['id'])
    assert child['caref'] is None
    assert child['parent_candidate']['id'] == root['id'] and child['parent_candidate']['reason'] == REASON


def test_smart_import_names_the_candidate(app, auth_client, made):
    tag, ski = _tag(), uuid.uuid4().bytes
    content = (_gost_pem(f'Gost SR {tag}', serial=_serial(), ski=ski)
               + _gost_pem(f'Gost SC {tag}', f'Gost SR {tag}', serial=_serial(), aki=ski))
    r = auth_client.post('/api/v2/import/execute', json={'content': content, 'options': {}})
    assert r.status_code == 200, r.data
    data = get_json(r)['data']
    made.extend(data['imported_ids']['cas'])
    with app.app_context():
        root = CA.query.filter_by(descr=f'Gost SR {tag}').one()
        child = CA.query.filter_by(descr=f'Gost SC {tag}').one()
        assert child.caref is None
        expected = {'ca_id': child.id, 'ca_name': child.descr, 'candidate': {'id': root.id, 'name': root.descr},
                    'algorithm': GOST, 'reason': REASON}
    assert data['unverifiable_parents'] == [expected]


def test_opnsense_api_import_names_the_candidate(app, auth_client, monkeypatch, made):
    from api.v2 import import_opnsense
    from tests.test_opnsense_import import _Session
    tag, ski = _tag(), uuid.uuid4().bytes

    def row(pem, descr):
        return {'uuid': str(uuid.uuid4()), 'refid': uuid.uuid4().hex[:13], 'descr': descr,
                'crt': base64.b64encode(pem.encode()).decode(), 'serial': '1'}
    rows = [row(_gost_pem(f'Gost OC {tag}', f'Gost OR {tag}', serial=_serial(), aki=ski), f'Gost OC {tag}'),
            row(_gost_pem(f'Gost OR {tag}', serial=_serial(), ski=ski), f'Gost OR {tag}')]
    monkeypatch.setattr(import_opnsense, 'create_session', lambda verify_ssl=True: _Session(rows, []))
    r = auth_client.post('/api/v2/import/opnsense/import', json={
        'host': '192.0.2.10', 'port': 443, 'api_key': 'k', 'api_secret': 's', 'verify_ssl': False, 'items': []})
    assert r.status_code == 200, r.data
    with app.app_context():
        root = CA.query.filter_by(refid=rows[1]['refid']).one()
        child = CA.query.filter_by(refid=rows[0]['refid']).one()
        made.extend([root.id, child.id])
        assert child.caref is None
        expected = {'ca_id': child.id, 'ca_name': child.descr, 'candidate': {'id': root.id, 'name': root.descr},
                    'algorithm': GOST, 'reason': REASON}
    assert json.loads(r.data)['data']['unverifiable_parents'] == [expected]


