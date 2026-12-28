"""Prefill from a file (#474): a certificate that is not stored, read in the detail shape.

POST /api/v2/certificates/prefill and POST /api/v2/cas/prefill answer, for one PEM certificate,
what GET /api/v2/certificates/<id> and GET /api/v2/cas/<id> answer once that same certificate is
imported: the issue and creation forms map both alike. Nothing is stored. The issuing CA (or the
parent) is named only when the file's AKI is the SKI of a CA the caller may use.
"""
import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from models import CA, Certificate, db
from tests.ca_scope_support import world  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

# Keys of the detail that describe a stored row, not the certificate: a file has none of them
CERT_RECORD = {'id', 'refid', 'descr', 'created_at', 'created_by', 'chain_status', 'compliance',
               'revocation_published', 'ocsp_answers_revocation', 'local_revocation_lift',
               'related_on_hold_id', 'client_renews', 'replaced_by_id', 'ct_scts', 'imported_from',
               'previous_versions', 'old_certificate_default'}
CA_RECORD = {'id', 'refid', 'descr', 'name', 'created_at', 'created_by', 'certs', 'previous_certificates',
             'crlStatus', 'nextCrlUpdate', 'parent_candidate'}


def _name(cn, *extra):
    return x509.Name([*extra, x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _sign(subject, issuer_name, key, issuer_key, *, ca, path=None, extra=()):
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer_name)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=90))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=path), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                              critical=False))
    for ext, critical in extra:
        builder = builder.add_extension(ext, critical=critical)
    return builder.sign(issuer_key, hashes.SHA256())


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture(scope='module')
def chain():
    """A root, an intermediate under it (name constraints, path length 0), a leaf under that."""
    tag = uuid.uuid4().hex[:8]
    rk, ik, lk = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
    root_name = _name(f'Prefill Root {tag}', x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example'))
    root = _sign(root_name, root_name, rk, rk, ca=True, extra=[
        (x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)])
    inter_name = _name(f'Prefill Issuing {tag}', x509.NameAttribute(NameOID.COUNTRY_NAME, 'FR'),
                       x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example'),
                       x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'PKI'))
    inter = _sign(inter_name, root_name, ik, rk, ca=True, path=0, extra=[
        (x509.KeyUsage(True, False, False, False, False, True, True, False, False), True),
        (x509.NameConstraints(permitted_subtrees=[x509.DNSName('example.test')], excluded_subtrees=None), True),
        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example'),
                           x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Web'),
                           x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Edge'),
                           x509.NameAttribute(NameOID.COMMON_NAME, f'web-{tag}.example.test')])
    leaf = _sign(leaf_name, inter_name, lk, ik, ca=False, extra=[
        (x509.KeyUsage(True, False, False, False, False, False, False, False, False), True),
        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]), False),
        (x509.SubjectAlternativeName([x509.DNSName(f'web-{tag}.example.test'), x509.DNSName('www.example.test'),
                                      x509.RFC822Name('ops@example.test')]), False),
        (x509.CertificatePolicies([x509.PolicyInformation(x509.ObjectIdentifier('2.23.140.1.2.2'), None)]), False),
        (x509.TLSFeature([x509.TLSFeatureType.status_request]), False),
        (x509.UnrecognizedExtension(x509.ObjectIdentifier('1.3.6.1.4.1.32473.1'), b'\x05\x00'), False)])
    return {'root': _pem(root), 'inter': _pem(inter), 'leaf': _pem(leaf), 'leaf_key': lk}


def _data(r, status=200):
    assert r.status_code == status, (r.status_code, r.data[:400])
    return r.get_json()['data']


def _import_ca(auth_client, pem):
    return _data(auth_client.post('/api/v2/cas/import', data={'pem_content': pem},
                                  content_type='multipart/form-data'), 201)


@pytest.fixture(scope='module')
def stored(auth_client, chain):
    """The root and the intermediate imported as CAs, the leaf as a certificate."""
    root = _import_ca(auth_client, chain['root'])
    inter = _import_ca(auth_client, chain['inter'])
    leaf = _data(auth_client.post('/api/v2/certificates/import', data={'pem_content': chain['leaf']},
                                  content_type='multipart/form-data'), 201)
    return {'root': root, 'inter': inter, 'leaf': leaf}


def _rows(app):
    with app.app_context():
        return db.session.query(Certificate).count(), db.session.query(CA).count()


def test_a_certificate_file_reads_as_its_stored_detail(app, auth_client, chain, stored):
    detail = _data(auth_client.get(f"/api/v2/certificates/{stored['leaf']['id']}"))
    before = _rows(app)
    read = _data(auth_client.post('/api/v2/certificates/prefill', json={'pem': chain['leaf']}))
    assert _rows(app) == before, 'a prefill stores nothing'
    assert set(read) == set(detail)
    assert {k: read[k] for k in set(read) - CERT_RECORD} == {k: detail[k] for k in set(detail) - CERT_RECORD}
    # What the issue form maps, said once more where it matters
    assert read['caref'] == stored['inter']['refid']
    assert read['extensions']['subject_alt_names'] == detail['extensions']['subject_alt_names']
    assert read['id'] is None and read['chain_status'] is None


def test_a_ca_file_reads_as_its_stored_detail(app, auth_client, chain, stored):
    detail = _data(auth_client.get(f"/api/v2/cas/{stored['inter']['id']}"))
    before = _rows(app)
    read = _data(auth_client.post('/api/v2/cas/prefill', json={'pem': chain['inter']}))
    assert _rows(app) == before, 'a prefill stores nothing'
    assert set(read) == set(detail)
    assert {k: read[k] for k in set(read) - CA_RECORD} == {k: detail[k] for k in set(detail) - CA_RECORD}
    assert read['parent_id'] == stored['root']['id']
    assert read['type'] == 'intermediate' and read['extensions']['name_constraints']
    assert read['id'] is None and read['parent_candidate'] is None


def test_a_root_file_has_no_parent(auth_client, chain, stored):
    read = _data(auth_client.post('/api/v2/cas/prefill', json={'pem': chain['root']}))
    assert read['is_root'] is True and read['parent_id'] is None and read['caref'] is None


def _limited(world, app, permissions, scoped, ca_ids):  # noqa: F811
    user = world.user(custom_role=world.role(permissions=permissions, scoped=scoped, ca_ids=ca_ids))
    return world.login(user)[0]


def test_the_issuing_ca_is_named_only_within_the_scope(app, auth_client, chain, stored, world):  # noqa: F811
    other = world.ca()
    outside = _limited(world, app, [], ['write:certificates', 'read:certificates', 'read:cas'], [other])
    read = _data(outside.post('/api/v2/certificates/prefill', json={'pem': chain['leaf']}))
    assert read['caref'] is None
    assert stored['inter']['refid'] not in str(read)
    inside = _limited(world, app, [], ['write:certificates', 'read:certificates', 'read:cas'],
                      [stored['inter']['id']])
    assert _data(inside.post('/api/v2/certificates/prefill', json={'pem': chain['leaf']}))['caref'] \
        == stored['inter']['refid']


def test_a_ca_writer_reads_the_parent_whatever_its_read_limit(app, auth_client, chain, stored, world):  # noqa: F811
    # write:cas on every CA holds read:cas on every CA: a stored read:cas limit names the parent all the same
    other = world.ca()
    for limit in ([other], [stored['root']['id']]):
        caller = _limited(world, app, ['write:cas'], ['read:cas'], limit)
        read = _data(caller.post('/api/v2/cas/prefill', json={'pem': chain['inter']}))
        assert read['parent_id'] == stored['root']['id'] and read['caref'] == stored['root']['refid'], read


def test_the_rights_are_those_of_the_issuance_routes(app, chain, world):  # noqa: F811
    certs_only = _limited(world, app, ['write:certificates', 'read:cas'], [], [])
    assert certs_only.post('/api/v2/certificates/prefill', json={'pem': chain['leaf']}).status_code == 200
    assert certs_only.post('/api/v2/cas/prefill', json={'pem': chain['inter']}).status_code == 403
    reader = _limited(world, app, ['read:certificates', 'read:cas'], [], [])
    assert reader.post('/api/v2/certificates/prefill', json={'pem': chain['leaf']}).status_code == 403
    assert reader.post('/api/v2/cas/prefill', json={'pem': chain['inter']}).status_code == 403


@pytest.mark.parametrize('route', ['/api/v2/certificates/prefill', '/api/v2/cas/prefill'])
def test_only_one_certificate_block_is_read(auth_client, chain, route):
    key = chain['leaf_key'].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()).decode()
    refused = [
        {}, {'pem': ''}, {'pem': 12}, {'pem': 'not a certificate'},
        {'pem': chain['leaf'] + key}, {'pem': key}, {'pem': chain['leaf'] + chain['inter']},
        {'pem': '-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n'},
        {'pem': base64.b64encode(b'\x30\x03\x02\x01\x01').decode()},
    ]
    # A DER key sent as a CERTIFICATE block: refused, and none of it is echoed
    key_der = base64.b64encode(chain['leaf_key'].private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())).decode()
    refused.append({'pem': f'-----BEGIN CERTIFICATE-----\n{key_der}\n-----END CERTIFICATE-----\n'})
    for body in refused:
        r = auth_client.post(route, json=body)
        assert r.status_code == 400, (body, r.status_code, r.data[:200])
        assert b'PRIVATE KEY' not in r.data and key_der[20:60].encode() not in r.data
    assert auth_client.post(route, data='[]', content_type='application/json').status_code == 400


@pytest.mark.parametrize('route', ['/api/v2/certificates/prefill', '/api/v2/cas/prefill'])
def test_the_input_size_is_bounded(auth_client, chain, route):
    padded = chain['leaf'] + '\n' * (256 * 1024)
    r = auth_client.post(route, json={'pem': padded})
    assert r.status_code == 413, (r.status_code, r.data[:200])


def _match_in_child(text, conn):
    from api.v2 import prefill
    conn.send(prefill.is_one_certificate(text))


def test_the_block_check_is_linear_in_the_input(auth_client):
    """A BEGIN line and 200 KB of whitespace with no END line is refused at once, never backtracked."""
    import multiprocessing
    import time
    text = '-----BEGIN CERTIFICATE-----' + '\n' * (200 * 1024)
    # In a child: a backtracking check never returns, and the parent stays free to fail the test
    ctx = multiprocessing.get_context('fork')
    parent_end, child_end = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_match_in_child, args=(text, child_end))
    child.start()
    ready = parent_end.poll(5)
    if not ready:
        child.kill()
    child.join(5)
    assert ready, 'the one-certificate check backtracks on a BEGIN line with no END line'
    assert parent_end.recv() is False
    for route in ('/api/v2/certificates/prefill', '/api/v2/cas/prefill'):
        started = time.monotonic()
        r = auth_client.post(route, json={'pem': text})
        assert r.status_code == 400 and time.monotonic() - started < 1, route


def test_a_ca_file_runs_none_of_the_record_computations(auth_client, monkeypatch, caplog):
    """No parent proposal over every CA, no revocation record, no chain walk, no journal line for a CA
    that does not exist: the file is read, never stored."""
    import logging
    from services.ca import parent_confirmation
    from tests.fixtures.cross_pki import make_cert, new_key
    from tests.test_ca_non_positive_serial import with_serial
    ran = []
    for owner, name, answer in ((parent_confirmation, 'proposal', None),
                                (CA, '_persisted_revocation_uncached', None),
                                (CA, 'chain_revocation_cause', (None, None))):
        monkeypatch.setattr(owner, name, lambda *a, _name=name, _answer=answer, **k: ran.append(_name) or _answer)
    # An intermediate whose root is not stored: no caref, so a parent would be proposed
    rk, ik = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    tag = uuid.uuid4().hex[:8]
    inter = _sign(_name(f'Unstored Issuing {tag}'), _name(f'Unstored Root {tag}'), ik, rk, ca=True)
    assert _data(auth_client.post('/api/v2/cas/prefill', json={'pem': _pem(inter)}))['parent_id'] is None
    key = new_key()
    zero = x509.load_der_x509_certificate(with_serial(make_cert(f'Serial zero {tag}', key), key, b'\x00'))
    with caplog.at_level(logging.WARNING):
        caplog.clear()
        read = _data(auth_client.post('/api/v2/cas/prefill', json={'pem': _pem(zero)}))
    assert read['serial_non_positive'] is True
    assert ran == []
    assert not [r for r in caplog.records if 'serial of' in r.getMessage()], caplog.text
