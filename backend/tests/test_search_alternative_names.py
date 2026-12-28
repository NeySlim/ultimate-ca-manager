"""The searches find a certificate by any of its alternative names, on both engines."""
import json
import uuid
from datetime import timedelta

import pytest

from models import Certificate, db
from tests.dashboard_pem import self_signed
from utils.datetime_utils import utc_now

from cryptography.hazmat.primitives.asymmetric import ec

SANS = {'san_dns': ['www.shop-san.test', 'xn--caf-dma.san.test', '*.wild_san.test'], 'san_ip': ['192.0.2.77', '2001:db8::77'],
        'san_email': ['ops@mail-san.test'], 'san_uri': ['spiffe://cluster-san/ns/app'], 'san_upn': ['andré@corp-san.test']}


@pytest.fixture
def row(app):
    """One certificate and one waiting request that no search reaches but by their alternative names."""
    pem = self_signed(ec.generate_private_key(ec.SECP256R1()))
    with app.app_context():
        kw = dict(subject='CN=plain', issuer='CN=plain', valid_from=utc_now(), valid_to=utc_now() + timedelta(days=90),
                  **{k: json.dumps(v) for k, v in SANS.items()})
        cert = Certificate(refid=str(uuid.uuid4()), descr='plain', crt=pem, serial_number='1', **kw)
        other = Certificate(refid=str(uuid.uuid4()), descr='plain', crt=pem, serial_number='2', **{
            **kw, **dict.fromkeys(SANS), 'san_dns': '["wwwXshop-san.test"]'})
        waiting = Certificate(refid=str(uuid.uuid4()), descr='plain', csr=pem, **dict(kw, valid_to=None))
        db.session.add_all([cert, other, waiting])
        db.session.commit()
        ids = [cert.id, other.id, waiting.id]
    yield ids
    with app.app_context():
        Certificate.query.filter(Certificate.id.in_(ids)).delete(synchronize_session=False)
        db.session.commit()


def _found(client, url, text, ids):
    data = client.get(url, query_string={'search': text, 'q': text, 'per_page': 100, 'limit': 20}).get_json()['data']
    return [r['id'] for r in (data['certificates'] if isinstance(data, dict) else data) if r['id'] in ids]


@pytest.mark.parametrize('text', [
    'www.shop-san.test', 'WWW.Shop-San', '192.0.2.77', '2001:DB8:0:0::77', '[2001:db8::77]', 'ops@mail-san', 'spiffe://cluster-san/ns',
    'andré@corp-san', 'café.san.test', '*.wild_san'])
def test_every_kind_of_alternative_name_is_found(auth_client, row, text):
    cert, other, waiting = row
    assert _found(auth_client, '/api/v2/certificates', text, row) == [cert]
    assert _found(auth_client, '/api/v2/csrs', text, row) == [waiting]
    assert sorted(_found(auth_client, '/api/v2/search', text, row)) == [cert, waiting]


@pytest.mark.parametrize('text', ['www_shop-san', 'wild%', '", "', '[', ',', '\\u00e9'])
def test_a_wildcard_or_the_storage_of_the_list_finds_nothing(auth_client, row, text):
    assert _found(auth_client, '/api/v2/certificates', text, row) == []


def test_the_uri_of_a_certificate_issued_over_a_protocol_is_found(app, auth_client, create_ca):
    """EST, WSTEP and ACME share this signature: each kind of name fills its column."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import NameOID
    from models import CA
    from services.ca_service import CAService
    ca = create_ca(cn=f'SAN URI CA {uuid.uuid4().hex[:6]}')
    uri = f'spiffe://issued-{uuid.uuid4().hex[:8]}/ns/app'
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'uri-issued.test')]))
           .add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(uri)]), critical=False)
           .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256()))
    with app.app_context():
        pem, _ = CAService.sign_csr_from_crypto(ca=db.session.get(CA, ca['id']), csr=csr, validity_days=30, source='est')
        row = Certificate.query.filter_by(serial_number=str(x509.load_pem_x509_certificate(pem.encode()).serial_number)).one()
        ids = [row.id]
        assert json.loads(row.san_uri) == [uri]
    assert _found(auth_client, '/api/v2/certificates', uri, ids) == ids == _found(auth_client, '/api/v2/search', uri, ids)


def test_ten_thousand_certificates_are_searched_as_before(app, auth_client, row, monkeypatch):
    """Two searches of the same rows, with the alternative names and without: the same order of time."""
    import time

    from api.v2.certificates import cert_list
    pem = self_signed(ec.generate_private_key(ec.SECP256R1()))
    with app.app_context():
        db.session.execute(db.insert(Certificate), [dict(
            refid=str(uuid.uuid4()), descr=f'bulk {i}', subject=f'CN=bulk-{i}', issuer='CN=bulk', crt=pem, serial_number=str(9_000_000 + i),
            valid_to=utc_now() + timedelta(days=90), san_dns=json.dumps([f'a{i}.bulk.test', f'b{i}.bulk.test']), created_by='san-bulk')
            for i in range(10_000)])
        db.session.commit()

    def _best(text):
        times = []
        for _ in range(4):
            start = time.perf_counter()
            r = auth_client.get('/api/v2/certificates', query_string={'search': text, 'per_page': 50})
            times.append(time.perf_counter() - start)
        return min(times), r.get_json()['meta']['total']
    try:
        took, total = _best('b9999.bulk.test')
        assert total == 1
        with monkeypatch.context() as m:
            m.setattr(cert_list, 'san_search_terms', lambda _q: [])
            before, total = _best('b9999.bulk.test')
        assert total == 0
        print(f'SAN search over 10,000 rows: {took:.3f} s, without {before:.3f} s')
        assert took < before * 4 + 0.25
    finally:
        with app.app_context():
            Certificate.query.filter_by(created_by='san-bulk').delete(synchronize_session=False)
            db.session.commit()
