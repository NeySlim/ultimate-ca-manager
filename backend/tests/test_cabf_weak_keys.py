"""Weak keys under the CA/Browser Forum mode (#483): BR 6.1.6 and BR 6.1.1.3 item 5.

Known vectors are refused as a CSR's key, as a certificate's key at the gate and as the CA's
own key; sound keys pass. Each check has its cost measured and bounded.
"""
import base64
import datetime
import json
import math
import secrets
import time
import uuid

import pytest
from asn1crypto import csr as asn1_csr, keys as asn1_keys, x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID as EKU, NameOID

from services.cabf import checks, collect_notices, weak_keys
from services.cabf.errors import CabfRefused
from services.cabf.gate import gate
from tests import cabf_weak_key_lists_support as lists_support, cabf_weak_key_vectors as vectors
from tests.test_cabf_mode import dv_template, protocol_base_url  # noqa: F401 - fixtures

DV = '2.23.140.1.2.1'
NOW = datetime.datetime(2026, 12, 10, 12, 0, 0)
CA_NAME = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                     x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example Org'),
                     x509.NameAttribute(NameOID.COMMON_NAME, 'Example Root')])


class _Spy:
    def __init__(self, key):
        self.key, self.signed = key, 0

    def sign(self, data, *args):
        self.signed += 1
        return self.key.sign(data, *args)

    def public_key(self):
        return self.key.public_key()

    def __getattr__(self, name):
        return getattr(self.key, name)


class _SpyRSA(_Spy):
    pass


class _SpyEC(_Spy):
    pass


rsa.RSAPrivateKey.register(_SpyRSA)
ec.EllipticCurvePrivateKey.register(_SpyEC)


def _spki(n, e=65537, algorithm='rsa'):
    return asn1_keys.PublicKeyInfo({'algorithm': {'algorithm': algorithm},
                                    'public_key': asn1_keys.RSAPublicKey({'modulus': n, 'public_exponent': e})})


def _rsa_private(p, q, e=65537):
    d = pow(e, -1, math.lcm(p - 1, q - 1))
    return rsa.RSAPrivateNumbers(p, q, d, rsa.rsa_crt_dmp1(d, p), rsa.rsa_crt_dmq1(d, q), rsa.rsa_crt_iqmp(p, q),
                                 rsa.RSAPublicNumbers(e, p * q)).private_key()


CURVES = {'secp256r1': ec.SECP256R1, 'secp384r1': ec.SECP384R1, 'secp521r1': ec.SECP521R1}


@pytest.fixture
def debian_lists(tmp_path, monkeypatch):
    """Synthetic Debian lists: ``add(list name, modulus or x)`` lists a value the test generated."""
    listed = {}

    def add(name, value):
        listed.setdefault(name, []).append(value)
        lists_support.use(monkeypatch, lists_support.write_lists(tmp_path / 'lists', listed))
        return value
    return add


def _listed_rsa_2048(debian_lists):
    key = rsa.generate_private_key(65537, 2048)
    debian_lists('rsa-2048', key.public_key().public_numbers().n)
    return key


def _sound_modulus(bits):
    """A random modulus of *bits* bits that none of the factoring checks refuses."""
    n = _without_small_factors(secrets.randbits(bits) | (1 << (bits - 1)) | 1)
    assert n.bit_length() == bits
    return n


def _listed_spki(debian_lists, name):
    """The SubjectPublicKeyInfo of a key put in list *name*."""
    if name in CURVES:
        public = ec.generate_private_key(CURVES[name]()).public_key()
        debian_lists(name, public.public_numbers().x)
        return public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return _spki(debian_lists(name, _sound_modulus(int(name.split('-')[1]))))


def _codes(violations):
    return {v.code for v in violations}


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(checks, '_utc_now', lambda: NOW)


def _ca_certificate(key):
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (x509.CertificateBuilder().subject_name(CA_NAME).issuer_name(CA_NAME).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - datetime.timedelta(days=1)).not_valid_after(NOW + datetime.timedelta(days=3700))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(ski, critical=False)
            .sign(key, hashes.SHA256()))
    return cert, ski


@pytest.fixture
def signer(frozen):
    key = ec.generate_private_key(ec.SECP256R1())
    cert, ski = _ca_certificate(key)
    spy = _SpyEC(key)
    return {'spy': spy, 'ski': ski, 'key': gate(spy, checks.IssuerFacts.of_certificate(cert), 'test CA')}


SUB_NAME = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example Org'),
                      x509.NameAttribute(NameOID.COMMON_NAME, 'Example Sub')])


def _leaf(ski, public_key, *, ca=False):
    builder = (x509.CertificateBuilder().subject_name(SUB_NAME if ca else x509.Name([])).issuer_name(CA_NAME)
               .public_key(public_key).serial_number(x509.random_serial_number())
               .not_valid_before(NOW - datetime.timedelta(minutes=15)).not_valid_after(NOW + datetime.timedelta(days=90))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               .add_extension(x509.KeyUsage(True, False, False, False, False, ca, ca, False, False), critical=True)
               .add_extension(x509.AuthorityKeyIdentifier(ski.digest, None, None), critical=False)
               .add_extension(x509.CertificatePolicies([x509.PolicyInformation(x509.ObjectIdentifier(DV), None)]),
                              critical=False)
               .add_extension(x509.AuthorityInformationAccess([x509.AccessDescription(
                   x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                   x509.UniformResourceIdentifier('http://pki.example.com/ca.crt'))]), critical=False)
               .add_extension(x509.CRLDistributionPoints([x509.DistributionPoint(
                   [x509.UniformResourceIdentifier('http://pki.example.com/ca.crl')], None, None, None)]),
                   critical=False))
    builder = builder.add_extension(x509.ExtendedKeyUsage([EKU.SERVER_AUTH]), critical=False)
    if ca:
        return builder.add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
    return (builder
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('www.example.com')]), critical=True))


def _gate_refusal(signer, spki):
    """The gate's refusal of a server certificate for *spki*, put in the TBS bytes pyca would sign."""
    captured = {}

    class Capture(_SpyEC):
        def sign(self, data, *args):
            captured['tbs'] = data
            raise RuntimeError('captured')
    try:
        _leaf(signer['ski'], ec.generate_private_key(ec.SECP256R1()).public_key()).sign(
            Capture(signer['spy'].key), hashes.SHA256())
    except RuntimeError:
        pass
    tbs = asn1_x509.TbsCertificate.load(captured['tbs'])
    tbs['subject_public_key_info'] = asn1_keys.PublicKeyInfo.load(spki.dump() if hasattr(spki, 'dump') else spki)
    with pytest.raises(CabfRefused) as caught:
        signer['key'].sign(tbs.dump(force=True), ec.ECDSA(hashes.SHA256()))
    assert signer['spy'].signed == 0, 'the real key signed a refused certificate'
    return caught.value.violations


def _csr_with_spki(spki):
    """A CSR whose key is *spki*; its signature does not verify, the key is refused before that."""
    key = ec.generate_private_key(ec.SECP256R1())
    request = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).add_extension(
        x509.SubjectAlternativeName([x509.DNSName('www.example.com')]), critical=False).sign(key, hashes.SHA256())
    raw = asn1_csr.CertificationRequest.load(request.public_bytes(serialization.Encoding.DER))
    raw['certification_request_info']['subject_pk_info'] = asn1_keys.PublicKeyInfo.load(
        spki.dump() if hasattr(spki, 'dump') else spki)
    return x509.load_der_x509_csr(raw.dump(force=True))


def _request_refusal(signer, spki):
    with pytest.raises(CabfRefused) as caught:
        signer['key'].cabf_check_request(_csr_with_spki(spki))
    return caught.value.violations


def _refused_everywhere(signer, spki):
    """Codes the CSR check and the gate both refuse *spki* with."""
    at_request, at_gate = _codes(_request_refusal(signer, spki)), _codes(_gate_refusal(signer, spki))
    assert at_request <= at_gate, (at_request, at_gate)
    return at_request


# ---- BR 6.1.1.3: the Debian weak key lists ------------------------------------------------------------

@pytest.mark.parametrize('name', lists_support.NAMES)
def test_a_debian_weak_key_of_each_list_is_refused(signer, debian_lists, name):
    spki = _listed_spki(debian_lists, name)
    assert 'cabf.key_debian_weak' in _refused_everywhere(signer, spki)


@pytest.mark.parametrize('name', lists_support.NAMES)
def test_a_key_its_list_lacks_is_signed(signer, debian_lists, name):
    debian_lists(name, 3)  # a list that holds another value
    public = (ec.generate_private_key(CURVES[name]()).public_key() if name in CURVES
              else rsa.RSAPublicNumbers(65537, _sound_modulus(int(name.split('-')[1]))).public_key())
    _leaf(signer['ski'], public).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


def test_a_debian_weak_modulus_is_refused_whatever_its_exponent(signer, debian_lists):
    """The lists hash the modulus: a Debian modulus is as weak with another exponent."""
    n = _listed_rsa_2048(debian_lists).public_key().public_numbers().n
    assert 'cabf.key_debian_weak' in _refused_everywhere(signer, _spki(n, 3))


def test_an_rsa_size_the_lists_lack_is_refused_for_a_subscriber_only(signer):
    """BR 6.1.1.3 item 5.1: every RSA key up to 8192 bits is checked, and the lists stop at four sizes."""
    key = rsa.generate_private_key(65537, 2056)
    spki = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert _refused_everywhere(signer, spki) == {'cabf.key_debian_unchecked_size'}
    # A subordinate CA's key is not a subscriber's: signed
    _leaf(signer['ski'], key.public_key(), ca=True).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


def test_an_rsa_key_above_8192_bits_is_not_held_to_the_lists(monkeypatch):
    monkeypatch.setattr(weak_keys, '_modulus_weakness', lambda n: ())
    n = (1 << 8199) | 1
    assert weak_keys.rsa_violations(n, 65537) == []
    assert _codes(weak_keys.rsa_violations(n >> 16, 65537)) == {'cabf.key_debian_unchecked_size'}


@pytest.mark.parametrize('make', [lambda: ec.generate_private_key(ec.SECP256R1()),
                                  lambda: rsa.generate_private_key(65537, 2048)], ids=['p256', 'rsa2048'])
def test_a_missing_list_refuses_instead_of_admitting(signer, monkeypatch, tmp_path, make):
    lists_support.use(monkeypatch, tmp_path / 'lists')  # no lists, and no network to fetch them
    spki = make().public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert _codes(_request_refusal(signer, spki)) == {'cabf.weak_key_list_unavailable'}


# ---- BR 6.1.1.3: ROCA and close primes ------------------------------------------------------------------

def test_the_roca_masks_are_those_of_the_reference_detector():
    """The first masks of github.com/crocs-muni/roca (detect.py, ``prints``)."""
    assert weak_keys.ROCA_MASKS[:8] == (6, 30, 126, 1026, 5658, 107286, 199410, 8388606)


@pytest.mark.parametrize('n', [vectors.ROCA_MODULUS, vectors.ROCA_P * vectors.ROCA_Q], ids=['mod03', 'built'])
def test_a_roca_key_is_refused(signer, n):
    assert n.bit_length() == 2048
    assert 'cabf.key_roca' in _refused_everywhere(signer, _spki(n))


@pytest.mark.parametrize('q', [vectors.CLOSE_Q_ROUND_0, vectors.CLOSE_Q_ROUND_99], ids=['round-0', 'round-99'])
def test_primes_fermat_factors_within_100_rounds_are_refused(signer, q):
    n = vectors.CLOSE_P * q
    assert n.bit_length() == 2048 and weak_keys.fermat_round(n) is not None
    assert 'cabf.key_close_primes' in _refused_everywhere(signer, _spki(n))


def test_primes_fermat_needs_101_rounds_for_are_signed(signer):
    key = _rsa_private(vectors.CLOSE_P, vectors.CLOSE_Q_ROUND_100)
    assert weak_keys.fermat_round(key.public_key().public_numbers().n, 101) == 100
    _leaf(signer['ski'], key.public_key()).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


# ---- BR 6.1.6: the exponent and a modulus anyone factors --------------------------------------------

@pytest.mark.parametrize('e', [1, 2, 4, 65536], ids=['one', 'two', 'four', 'even'])
def test_an_exponent_that_is_even_or_below_3_is_refused(signer, e):
    n = rsa.generate_private_key(65537, 2048).public_key().public_numbers().n
    violations = _request_refusal(signer, _spki(n, e))
    assert 'cabf.key_rsa_exponent' in _codes(violations)
    assert {v.section for v in violations if v.code == 'cabf.key_rsa_exponent'} == {'6.1.6'}
    assert 'cabf.key_rsa_exponent' in _codes(_gate_refusal(signer, _spki(n, e)))


def test_exponent_3_is_signed_with_a_notice(signer):
    """BR 6.1.6: odd and 3 or more SHALL; 2^16+1 to 2^256-1 SHOULD, a notice."""
    key = rsa.generate_private_key(3, 2048)
    with collect_notices() as notices:
        _leaf(signer['ski'], key.public_key()).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1
    assert any('exponent' in n for n in notices), notices


def _without_small_factors(start):
    small = math.prod(p for p in range(2, 752) if all(p % d for d in range(2, math.isqrt(p) + 1)))
    while math.gcd(start, small) != 1:
        start += 2
    return start


def _modulus(kind):
    if kind == 'factor-3':
        return 3 * _without_small_factors((1 << 2046) + 1)
    if kind == 'factor-751':
        return 751 * _without_small_factors((1 << 2038) + 1)
    if kind == 'square':
        return rsa.generate_private_key(65537, 2048).private_numbers().p ** 2
    while True:  # the cube of a 688-bit prime has 2063 or 2064 bits; BR 6.1.5 wants the latter
        n = rsa.generate_private_key(65537, 1376).private_numbers().p ** 3
        if n.bit_length() == 2064:
            return n


@pytest.mark.parametrize('kind', ['factor-3', 'factor-751', 'square', 'cube'])
def test_a_modulus_anyone_factors_is_refused(signer, kind):
    n = _modulus(kind)
    assert n.bit_length() % 8 == 0 and n.bit_length() >= 2048
    assert 'cabf.key_rsa_modulus_factorable' in _refused_everywhere(signer, _spki(n))


def test_the_small_factor_bound_is_752():
    assert weak_keys.small_factor(751 * _without_small_factors((1 << 2038) + 1)) == 751
    assert weak_keys.small_factor(757 * _without_small_factors((1 << 2038) + 1)) is None


# ---- the CA's own key ---------------------------------------------------------------------------

def test_a_weak_ca_key_blocks_the_activation_and_signs_nothing(frozen, debian_lists):
    weak = _listed_rsa_2048(debian_lists)
    assert 'cabf.ca_key_debian_weak' in _codes(checks.ca_key_violations(weak.public_key()))
    roca = rsa.RSAPublicNumbers(65537, vectors.ROCA_MODULUS).public_key()
    assert 'cabf.ca_key_roca' in _codes(checks.ca_key_violations(roca))
    cert, ski = _ca_certificate(weak)
    spy = _SpyRSA(weak)
    gated = gate(spy, checks.IssuerFacts.of_certificate(cert), 'weak CA')
    with pytest.raises(CabfRefused) as caught:
        _leaf(ski, ec.generate_private_key(ec.SECP256R1()).public_key()).sign(gated, hashes.SHA256())
    assert 'cabf.ca_key_debian_weak' in _codes(caught.value.violations) and spy.signed == 0
    # What is not a certificate (a CRL) still signs: lot 4 owns the CRL checks
    gated.sign(b'\x31\x00', padding.PKCS1v15(), hashes.SHA256())
    assert spy.signed == 1


def test_a_ca_key_of_a_size_the_lists_lack_is_admitted():
    """The size rule is the subscriber's (BR 6.1.1.3); a CA key is held to BR 6.1.5, 6.1.6 and the vectors."""
    assert checks.ca_key_violations(rsa.generate_private_key(65537, 2056).public_key()) == []


# ---- sound keys ---------------------------------------------------------------------------------

@pytest.mark.parametrize('make', [
    lambda: rsa.generate_private_key(65537, 2048), lambda: rsa.generate_private_key(65537, 3072),
    lambda: rsa.generate_private_key(65537, 4096), lambda: ec.generate_private_key(ec.SECP256R1()),
    lambda: ec.generate_private_key(ec.SECP384R1()), lambda: ec.generate_private_key(ec.SECP521R1()),
], ids=['rsa2048', 'rsa3072', 'rsa4096', 'p256', 'p384', 'p521'])
def test_a_sound_key_is_signed(signer, make):
    key = make()
    request = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).sign(key, hashes.SHA256())
    signer['key'].cabf_check_request(request)
    assert checks.ca_key_violations(key.public_key()) == []
    _leaf(signer['ski'], key.public_key()).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


# ---- cost ----------------------------------------------------------------------------------------

# Per check, uncached, best of five: measured near 2 ms (Fermat, RSA-8192) on a development machine
CHECK_BUDGET = 0.05


def _best(check, value):
    times = []
    for _ in range(5):
        weak_keys._modulus_weakness.cache_clear()
        start = time.perf_counter()
        check(value)
        times.append(time.perf_counter() - start)
    return min(times)


@pytest.mark.parametrize('bits', [2048, 8192])
def test_each_rsa_check_costs_less_than_its_budget(bits):
    n = _sound_modulus(bits)
    costs = {
        'exponent and size': _best(lambda m: weak_keys.rsa_violations(m, 2), n),
        'small factors': _best(weak_keys.small_factor, n),
        'perfect power': _best(weak_keys.perfect_power, n),
        'debian': _best(weak_keys.is_debian_weak_rsa, n),
        'roca': _best(weak_keys.has_roca_fingerprint, n),
        'fermat 100 rounds': _best(weak_keys.fermat_round, n),
        'whole csr check': _best(lambda m: checks.request_key_violations(_csr_with_spki(_spki(m))), n),
    }
    over = {k: f'{v * 1000:.2f} ms' for k, v in costs.items() if v > CHECK_BUDGET}
    assert not over, over


@pytest.mark.parametrize('name', ['secp256r1', 'secp521r1'])
def test_the_ec_check_costs_less_than_its_budget(name):
    spki = ec.generate_private_key(CURVES[name]()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    assert _best(checks._subject_key_violations, spki) < CHECK_BUDGET


# ---- through the application ------------------------------------------------------------------

JSON = 'application/json'


@pytest.fixture
def mode_ca(app, auth_client, create_ca, monkeypatch):
    import dns.resolver
    from tests.test_cabf_mode import _issuing_ca

    def no_caa(name, rdtype):
        raise dns.resolver.NXDOMAIN()
    # No CAA record, the CA's own CAA name configured (BR 4.2.2.1): no lookup leaves the test
    monkeypatch.setattr(dns.resolver, 'resolve', no_caa)
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', lambda: ['ucm.example.com'])
    return _issuing_ca(app, auth_client, create_ca)  # a root signs no subscriber certificate (BR 6.1.7)


@pytest.fixture
def real_signatures(monkeypatch):
    import services.hsm.ca_key_loader as loader
    real, calls = loader.bind_signature_scheme, []

    def spied(key, scheme):
        bound = real(key, scheme)
        spy = (_SpyRSA if isinstance(bound, rsa.RSAPrivateKey) else _SpyEC)(bound)
        calls.append(spy)
        return spy
    monkeypatch.setattr(loader, 'bind_signature_scheme', spied)
    return calls


def _store_csr(app, pem: bytes):
    from models import Certificate, db
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr='weak', source='manual', csr=base64.b64encode(pem).decode())
        db.session.add(row)
        db.session.commit()
        return row.id


def _signed_csr(key):
    return x509.CertificateSigningRequestBuilder().subject_name(x509.Name([])).add_extension(
        x509.SubjectAlternativeName([x509.DNSName('weak.example.com')]), critical=False).sign(
        key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


def _sign_route(auth_client, ca_id, cert_id, template_id):
    return auth_client.post(f'/api/v2/csrs/{cert_id}/sign', content_type=JSON, data=json.dumps(
        {'ca_id': ca_id, 'validity_days': 90, 'template_id': template_id}))


def _route_codes(response):
    from services.cabf import PROBLEM_TYPE
    body = response.get_json()
    assert response.status_code == 400 and body['type'] == PROBLEM_TYPE, body
    return {v['code'] for v in body['details']['violations']}


def _unsigned(app, cert_id):
    from models import Certificate, db
    with app.app_context():
        return db.session.get(Certificate, cert_id).crt in (None, '')


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
@pytest.mark.parametrize('case,code', [
    ('debian', 'cabf.key_debian_weak'), ('roca', 'cabf.key_roca'), ('close-primes', 'cabf.key_close_primes')])
def test_the_sign_csr_route_refuses_a_weak_key(app, auth_client, mode_ca, dv_template, real_signatures, debian_lists,
                                               case, code):
    key = {'debian': lambda: _listed_rsa_2048(debian_lists), 'roca': lambda: _rsa_private(vectors.ROCA_P, vectors.ROCA_Q),
           'close-primes': lambda: _rsa_private(vectors.CLOSE_P, vectors.CLOSE_Q_ROUND_0)}[case]()
    cert_id = _store_csr(app, _signed_csr(key))
    real_signatures.clear()
    r = _sign_route(auth_client, mode_ca['id'], cert_id, dv_template)
    assert _route_codes(r) == {code}
    assert all(spy.signed == 0 for spy in real_signatures) and _unsigned(app, cert_id)


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
def test_the_sign_csr_route_signs_a_sound_rsa_key(app, auth_client, mode_ca, dv_template, real_signatures):
    cert_id = _store_csr(app, _signed_csr(rsa.generate_private_key(65537, 3072)))
    r = _sign_route(auth_client, mode_ca['id'], cert_id, dv_template)
    assert r.status_code in (200, 201), r.get_json()
    assert not _unsigned(app, cert_id)


@pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_config_rows')
def test_a_ca_with_a_weak_key_cannot_turn_the_mode_on(app, auth_client, create_ca, debian_lists):
    """An imported CA whose key is a Debian weak key: the activation names it (BR 6.1.1.3)."""
    from models import CA, db
    ca = create_ca(cn=f'CABF weak {uuid.uuid4().hex[:6]}')
    cert, _ski = _ca_certificate(_listed_rsa_2048(debian_lists))
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.crt = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        db.session.commit()
    r = auth_client.patch(f'/api/v2/cas/{ca["id"]}', content_type=JSON, data=json.dumps({'cabfMode': True}))
    assert r.status_code == 409, r.get_json()
    assert 'cabf.ca_key_debian_weak' in {f['code'] for f in r.get_json()['details']['findings']}
    with app.app_context():
        assert db.session.get(CA, ca['id']).cabf_mode is False
