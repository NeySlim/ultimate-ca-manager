"""The gated key of a CA in CA/Browser Forum mode (#483): what it refuses, before its real key signs.

Each case builds a certificate with pyca and signs it with the gated key; a refusal names the
requirement (code and BR section) and the spy under the gate records no signature. A conform
TLS server certificate is signed once, and pkilint finds no ERROR in it.
"""
import datetime
import ipaddress

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID as EKU, NameOID
from cryptography.x509.name import _ASN1Type

from services.cabf import checks, lint
from services.cabf.errors import CabfRefused
from services.cabf.gate import gate, is_gated

DV = '2.23.140.1.2.1'
NOW = datetime.datetime(2026, 12, 10, 12, 0, 0)


class Spy:
    """The CA's real key, counting what it signs."""

    def __init__(self, key):
        self.key, self.signed = key, 0

    def sign(self, data, *args):
        self.signed += 1
        return self.key.sign(data, *args)

    def public_key(self):
        return self.key.public_key()

    def __getattr__(self, name):
        return getattr(self.key, name)


class SpyRSA(Spy):
    pass


class SpyEC(Spy):
    pass


rsa.RSAPrivateKey.register(SpyRSA)
ec.EllipticCurvePrivateKey.register(SpyEC)

CA_NAME = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                     x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example Org'),
                     x509.NameAttribute(NameOID.COMMON_NAME, 'Example Root')])


def _ca(key):
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (x509.CertificateBuilder().subject_name(CA_NAME).issuer_name(CA_NAME).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - datetime.timedelta(days=1)).not_valid_after(NOW + datetime.timedelta(days=3700))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(ski, critical=False)
            .sign(key, hashes.SHA256()))
    return cert, ski


@pytest.fixture
def frozen(monkeypatch):
    """The gate's clock at NOW unless a test moves it."""
    state = {'now': NOW}
    monkeypatch.setattr(checks, '_utc_now', lambda: state['now'])
    return state


@pytest.fixture(params=['ec', 'rsa'])
def signer(request, frozen):
    key = ec.generate_private_key(ec.SECP256R1()) if request.param == 'ec' else rsa.generate_private_key(65537, 2048)
    cert, ski = _ca(key)
    spy = (SpyEC if request.param == 'ec' else SpyRSA)(key)
    return {'spy': spy, 'key': gate(spy, checks.IssuerFacts.of_certificate(cert), 'test CA'), 'ski': ski}


def _leaf(signer, *, key=None, subject=None, san=None, eku=(EKU.SERVER_AUTH,), ku=None, policies=(DV,),
          serial=None, not_before=None, days=90, seconds=None, drop=(), extra=(), aki=None, issuer=None,
          aia='http://pki.example.com/ca.crt', cdp='http://pki.example.com/ca.crl'):
    key = key or ec.generate_private_key(ec.SECP256R1())
    not_before = not_before or NOW - datetime.timedelta(minutes=15)
    end = NOW + (datetime.timedelta(seconds=seconds) if seconds is not None else datetime.timedelta(days=days))
    subject = subject if subject is not None else x509.Name([])
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer or CA_NAME)
               .public_key(key.public_key()).serial_number(serial or x509.random_serial_number())
               .not_valid_before(not_before).not_valid_after(end))
    usage = ku or x509.KeyUsage(True, False, False, False, False, False, False, False, False)
    exts = {
        'bc': (x509.BasicConstraints(ca=False, path_length=None), True),
        'ku': (usage, True),
        'eku': (x509.ExtendedKeyUsage(list(eku)), False),
        'san': (x509.SubjectAlternativeName(san or [x509.DNSName('www.example.com')]), not list(subject)),
        'aki': (aki or x509.AuthorityKeyIdentifier(signer['ski'].digest, None, None), False),
        'policies': (x509.CertificatePolicies([
            p if isinstance(p, x509.PolicyInformation) else x509.PolicyInformation(x509.ObjectIdentifier(p), None)
            for p in policies]), False),
        'aia': (x509.AuthorityInformationAccess([x509.AccessDescription(
            x509.oid.AuthorityInformationAccessOID.CA_ISSUERS, x509.UniformResourceIdentifier(aia))]), False),
        'cdp': (x509.CRLDistributionPoints([x509.DistributionPoint(
            [x509.UniformResourceIdentifier(cdp)], None, None, None)]), False),
    }
    for name in drop:
        exts.pop(name)
    for value, critical in [*exts.values(), *extra]:
        builder = builder.add_extension(value, critical=critical)
    return builder


def _digest(signer):
    return hashes.SHA256()


def _refused(signer, builder, algorithm=None):
    with pytest.raises(CabfRefused) as caught:
        builder.sign(signer['key'], algorithm or _digest(signer))
    assert signer['spy'].signed == 0, 'the real key signed a refused certificate'
    return caught.value


def _codes(refusal):
    return {v.code for v in refusal.violations}


def _sections(refusal):
    return {v.section for v in refusal.violations}


def _lint_of(certificate):
    return lint.lint(certificate.public_bytes(serialization.Encoding.DER))


# ---- what is signed ------------------------------------------------------------------------

# WARNINGs a conform DV certificate may carry; any other fails (ETUDE 5.1)
ALLOWED_WARNINGS = {'cabf.serverauth.dv.common_name_attribute_present'}


def test_a_conform_tls_server_certificate_is_signed_once(signer):
    cert = _leaf(signer).sign(signer['key'], _digest(signer))
    assert signer['spy'].signed == 1
    errors, notices = _lint_of(cert)
    assert errors == [] and {n.code for n in notices} <= ALLOWED_WARNINGS


def test_the_gate_reads_as_the_key_it_wraps(signer):
    key = signer['key']
    assert is_gated(key)
    assert isinstance(key, (rsa.RSAPrivateKey, ec.EllipticCurvePrivateKey))
    assert key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) \
        == signer['spy'].public_key().public_bytes(serialization.Encoding.DER,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo)
    assert key.key_size == signer['spy'].key.key_size


def test_a_pss_bound_key_keeps_its_scheme_behind_the_gate(frozen):
    from utils.signing_hash import PssBoundRSAKey, rsa_padding_for
    raw = rsa.generate_private_key(65537, 2048)
    cert, _ski = _ca(raw)
    gated = gate(PssBoundRSAKey(raw), checks.IssuerFacts.of_certificate(cert), 'pss CA')
    assert isinstance(rsa_padding_for(gated, hashes.SHA256()), padding.PSS)
    with pytest.raises(ValueError, match='RSA-PSS'):
        gated.sign(b'not a certificate', padding.PKCS1v15(), hashes.SHA256())


def test_what_is_not_a_certificate_is_signed_as_it_is(signer):
    """OCSP response, CMS attributes: signed as they are; a conform CRL too (test_cabf_crl_gate.py)."""
    crl = (x509.CertificateRevocationListBuilder().issuer_name(CA_NAME)
           .last_update(NOW).next_update(NOW + datetime.timedelta(days=1))
           .add_extension(x509.CRLNumber(1), critical=False)
           .add_extension(x509.AuthorityKeyIdentifier(signer['ski'].digest, None, None), critical=False)
           .sign(signer['key'], hashes.SHA256()))
    assert crl.is_signature_valid(signer['spy'].public_key())
    if isinstance(signer['spy'].key, rsa.RSAPrivateKey):
        signer['key'].sign(b'\x31\x00', padding.PKCS1v15(), hashes.SHA256())
    else:
        signer['key'].sign(b'\x31\x00', ec.ECDSA(hashes.SHA256()))
    assert signer['spy'].signed == 2


@pytest.mark.parametrize('what', ['certificate', 'crl'])
def test_without_the_der_parser_what_may_be_a_certificate_or_a_crl_is_refused(signer, monkeypatch, what):
    """pyasn1-alt-modules missing: nothing beginning as a SEQUENCE is signed unchecked (BR 4.3.1.2)."""
    import sys
    monkeypatch.setitem(sys.modules, 'pyasn1_alt_modules', None)
    if what == 'certificate':
        builder = _leaf(signer, eku=(EKU.CODE_SIGNING,), days=3650, serial=5)
    else:
        builder = (x509.CertificateRevocationListBuilder().issuer_name(CA_NAME)
                   .last_update(NOW).next_update(NOW + datetime.timedelta(days=400)))
    assert 'cabf.lint_unavailable' in _codes(_refused(signer, builder))
    if isinstance(signer['spy'].key, rsa.RSAPrivateKey):  # CMS attributes (a SET) are not a certificate
        signer['key'].sign(b'\x31\x00', padding.PKCS1v15(), hashes.SHA256())
    else:
        signer['key'].sign(b'\x31\x00', ec.ECDSA(hashes.SHA256()))
    assert signer['spy'].signed == 1


def test_a_tls_notice_reaches_the_collector(signer):
    from services.cabf import collect_notices
    with collect_notices() as notices:
        _leaf(signer, extra=[(x509.SubjectKeyIdentifier.from_public_key(
            ec.generate_private_key(ec.SECP256R1()).public_key()), False)]).sign(signer['key'], _digest(signer))
    assert any('subject_key_identifier' in n for n in notices), notices  # X10, NOT RECOMMENDED


# ---- K: keys and signature -----------------------------------------------------------------

def _rsa_2049():
    """An RSA key whose modulus has 2049 bits (OpenSSL rounds a 2049-bit request down): a prime of
    a 2050-bit key times one of a 2048-bit key, both with their two top bits set."""
    import math
    p = rsa.generate_private_key(65537, 2050).private_numbers().p
    q = rsa.generate_private_key(65537, 2048).private_numbers().p
    e = 65537
    d = pow(e, -1, math.lcm(p - 1, q - 1))
    key = rsa.RSAPrivateNumbers(p, q, d, rsa.rsa_crt_dmp1(d, p), rsa.rsa_crt_dmq1(d, q), rsa.rsa_crt_iqmp(p, q),
                                rsa.RSAPublicNumbers(e, p * q)).private_key()
    assert key.key_size == 2049
    return key


@pytest.mark.parametrize('make', [
    _rsa_2049,
    lambda: rsa.generate_private_key(65537, 1024),
    lambda: ec.generate_private_key(ec.BrainpoolP256R1()),
    lambda: ed25519.Ed25519PrivateKey.generate(),
], ids=['rsa-2049', 'rsa-1024', 'brainpool', 'ed25519'])
def test_k1_a_key_outside_rsa_and_the_nist_curves_is_refused(signer, make):
    refusal = _refused(signer, _leaf(signer, key=make()))
    assert '6.1.5' in _sections(refusal) or '7.1.3.1.2' in _sections(refusal), refusal.violations
    assert _codes(refusal) & {'cabf.key_rsa_size', 'cabf.key_curve', 'cabf.key_algorithm'}


def test_k1_an_ml_dsa_key_is_refused(signer):
    mldsa = pytest.importorskip('cryptography.hazmat.primitives.asymmetric.mldsa')
    try:
        key = mldsa.MLDSA65PrivateKey.generate()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f'ML-DSA unavailable: {exc}')
    assert 'cabf.key_algorithm' in _codes(_refused(signer, _leaf(signer, key=key)))


def _rsa_pss_spki(public_key):
    from asn1crypto import keys
    numbers = public_key.public_numbers()
    return keys.PublicKeyInfo({
        'algorithm': {'algorithm': 'rsassa_pss'},
        'public_key': keys.RSAPublicKey({'modulus': numbers.n, 'public_exponent': numbers.e}),
    })


def test_k4_an_rsa_pss_key_is_refused_in_the_bytes_and_in_the_csr(signer):
    from asn1crypto import x509 as asn1_x509
    leaf_key = rsa.generate_private_key(65537, 2048)
    captured = {}

    class Capture(SpyRSA if isinstance(signer['spy'].key, rsa.RSAPrivateKey) else SpyEC):
        def sign(self, data, *args):
            captured['tbs'] = data
            raise RuntimeError('captured')
    try:
        _leaf(signer, key=leaf_key).sign(Capture(signer['spy'].key), _digest(signer))
    except RuntimeError:
        pass
    tbs = asn1_x509.TbsCertificate.load(captured['tbs'])
    tbs['subject_public_key_info'] = _rsa_pss_spki(leaf_key.public_key())
    args = ((padding.PKCS1v15(), hashes.SHA256()) if isinstance(signer['spy'].key, rsa.RSAPrivateKey)
            else (ec.ECDSA(hashes.SHA256()),))
    with pytest.raises(CabfRefused) as caught:
        signer['key'].sign(tbs.dump(force=True), *args)
    assert 'cabf.key_algorithm' in _codes(caught.value) and signer['spy'].signed == 0

    from asn1crypto import csr as asn1_csr
    request = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'www.example.com')])).sign(leaf_key, hashes.SHA256())
    raw = asn1_csr.CertificationRequest.load(request.public_bytes(serialization.Encoding.DER))
    raw['certification_request_info']['subject_pk_info'] = _rsa_pss_spki(leaf_key.public_key())
    pss_request = x509.load_der_x509_csr(raw.dump(force=True))
    assert pss_request.public_key_algorithm_oid.dotted_string == '1.2.840.113549.1.1.10'
    with pytest.raises(CabfRefused, match='rsaEncryption|RSA'):
        signer['key'].cabf_check_request(pss_request)


def test_k8_a_p256_ca_signing_sha384_is_refused(frozen):
    key = ec.generate_private_key(ec.SECP256R1())
    cert, ski = _ca(key)
    signer = {'spy': SpyEC(key), 'ski': ski}
    signer['key'] = gate(signer['spy'], checks.IssuerFacts.of_certificate(cert), 'p256')
    refusal = _refused(signer, _leaf(signer), hashes.SHA384())
    assert 'cabf.ecdsa_digest' in _codes(refusal) and '7.1.3.2.2' in _sections(refusal)


def test_k8_rsa_pss_with_a_salt_other_than_the_digest_length_is_refused(frozen):
    key = rsa.generate_private_key(65537, 2048)
    cert, ski = _ca(key)
    signer = {'spy': SpyRSA(key), 'ski': ski}
    signer['key'] = gate(signer['spy'], checks.IssuerFacts.of_certificate(cert), 'rsa')
    with pytest.raises(CabfRefused) as caught:
        _leaf(signer).sign(signer['key'], hashes.SHA256(), rsa_padding=padding.PSS(
            mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH))
    assert 'cabf.rsa_pss_parameters' in _codes(caught.value) and signer['spy'].signed == 0
    _leaf(signer).sign(signer['key'], hashes.SHA384(), rsa_padding=padding.PSS(
        mgf=padding.MGF1(hashes.SHA384()), salt_length=hashes.SHA384.digest_size))
    assert signer['spy'].signed == 1


def test_k9_a_ca_key_outside_the_mode_cannot_be_gated():
    with pytest.raises(CabfRefused, match='6.1.5'):
        gate(ed25519.Ed25519PrivateKey.generate(), checks.SELF_SIGNED, 'ed25519')


# ---- B: base fields ------------------------------------------------------------------------

@pytest.mark.parametrize('serial', [1, 2 ** 62], ids=['one', 'below-64-bits'])
def test_b2_a_serial_not_drawn_from_64_random_bits_is_refused(signer, serial):
    refusal = _refused(signer, _leaf(signer, serial=serial))
    assert 'cabf.serial_number' in _codes(refusal)


def test_b3_an_issuer_reencoded_is_refused(signer):
    reencoded = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                           x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example Org'),
                           x509.NameAttribute(NameOID.COMMON_NAME, 'Example Root', _type=_ASN1Type.PrintableString)])
    assert reencoded.rfc4514_string() == CA_NAME.rfc4514_string()
    refusal = _refused(signer, _leaf(signer, issuer=reencoded))
    assert 'cabf.issuer_name_bytes' in _codes(refusal) and '7.1.4.1' in _sections(refusal)


def test_b6_two_hundred_days_asked_last_longer_than_two_hundred(signer):
    """UCM backdates notBefore by 15 minutes: 200 days asked are 200 days, 15 minutes and 1 second."""
    refusal = _refused(signer, _leaf(signer, days=200))
    assert 'cabf.validity_period' in _codes(refusal)
    # Ten minutes short of 200 days from the signature: still past 200 from notBefore
    assert 'cabf.validity_period' in _codes(_refused(signer, _leaf(signer, seconds=200 * 86400 - 600)))
    _leaf(signer, days=199).sign(signer['key'], _digest(signer))


def test_b6_the_maximum_is_the_one_in_force_on_the_day_of_issuance(signer, frozen):
    assert 'cabf.validity_period' in _codes(_refused(signer, _leaf(signer, days=201)))
    # After 2027-03-15 the maximum is 100 days, whatever the notBefore says
    frozen['now'] = datetime.datetime(2027, 4, 1)
    refusal = _refused(signer, _leaf(signer, days=101))
    assert 'cabf.validity_period' in _codes(refusal) and '6.3.2' in _sections(refusal)


def test_b6_schedule():
    from services.cabf.schedule import max_validity_days
    assert [max_validity_days(datetime.datetime(*d)) for d in
            ((2026, 3, 14, 23, 59), (2026, 3, 15), (2027, 3, 14, 23, 59), (2027, 3, 15), (2029, 3, 15))] \
        == [398, 200, 200, 100, 47]


# ---- X: extensions -------------------------------------------------------------------------

def test_x1_an_authority_key_identifier_other_than_the_ca_ski_is_refused(signer):
    for aki in (x509.AuthorityKeyIdentifier(b'\x01' * 20, None, None),
                x509.AuthorityKeyIdentifier(signer['ski'].digest, [x509.DirectoryName(CA_NAME)], 7)):
        refusal = _refused(signer, _leaf(signer, aki=aki))
        assert 'cabf.authority_key_identifier' in _codes(refusal)
    assert 'cabf.authority_key_identifier' in _codes(_refused(signer, _leaf(signer, drop=('aki',))))


@pytest.mark.parametrize('policies,code', [
    ((), 'certificate_policies_extension_absent'),
    ((DV, '2.23.140.1.2.2'), 'multiple_reserved_policy_oids'),
    ((DV, '2.5.29.32.0'), 'anypolicy_oid_present'),
    ((x509.PolicyInformation(x509.ObjectIdentifier(DV), [x509.UserNotice(None, 'notice')]),),
     'prohibited_certificate_policy_qualifier_type'),
], ids=['none', 'two-reserved', 'anypolicy', 'usernotice'])
def test_x2_certificate_policies(signer, policies, code):
    builder = _leaf(signer, drop=('policies',)) if not policies else _leaf(signer, policies=policies)
    refusal = _refused(signer, builder)
    assert any(code in c for c in _codes(refusal)), refusal.violations
    assert '7.1.2.7.9' in _sections(refusal)


@pytest.mark.parametrize('eku,code', [
    ((EKU.CLIENT_AUTH,), 'cabf.not_tls_server_certificate'),
    ((EKU.SERVER_AUTH, EKU.CODE_SIGNING), 'codesigning_eku_present'),
    ((EKU.SERVER_AUTH, EKU.ANY_EXTENDED_KEY_USAGE), 'anyeku_eku_present'),
], ids=['client-only', 'codesigning', 'anyeku'])
def test_x3_extended_key_usage(signer, eku, code):
    assert any(code in c for c in _codes(_refused(signer, _leaf(signer, eku=eku))))


def test_x4_non_repudiation_is_refused(signer):
    usage = x509.KeyUsage(True, True, True, False, False, False, False, False, False)
    refusal = _refused(signer, _leaf(signer, key=rsa.generate_private_key(65537, 2048), ku=usage))
    assert 'cabf.serverauth.subscriber_prohibited_ku_present' in _codes(refusal)
    assert '7.1.2.7.11' in _sections(refusal)


@pytest.mark.parametrize('extra', [
    x509.RFC822Name('someone@example.com'),
    x509.UniformResourceIdentifier('https://www.example.com/'),
    x509.OtherName(x509.ObjectIdentifier('1.3.6.1.4.1.311.20.2.3'), b'\x0c\x0fsomeone@example'),
], ids=['email', 'uri', 'upn'])
def test_x5_a_name_other_than_dns_or_ip_is_refused(signer, extra):
    refusal = _refused(signer, _leaf(signer, san=[x509.DNSName('www.example.com'), extra]))
    assert 'cabf.serverauth.prohibited_san_type' in _codes(refusal) and '7.1.2.7.12' in _sections(refusal)


def test_x6_basic_constraints_not_critical_is_refused(signer):
    refusal = _refused(signer, _leaf(signer, drop=('bc',), extra=[(x509.BasicConstraints(False, None), False)]))
    assert '7.1.2.7.8' in _sections(refusal)


def test_x7_name_constraints_on_a_leaf_is_refused(signer):
    refusal = _refused(signer, _leaf(signer, extra=[
        (x509.NameConstraints([x509.DNSName('example.com')], None), True)]))
    assert '7.1.2.7.6' in _sections(refusal)


def test_x8_a_ca_issuers_url_in_https_is_refused(signer):
    refusal = _refused(signer, _leaf(signer, aia='https://pki.example.com/ca.crt'))
    assert 'cabf.serverauth.aia_location_uri_not_http' in _codes(refusal)


def test_x9_a_crl_distribution_point_in_https_is_refused(signer):
    refusal = _refused(signer, _leaf(signer, cdp='https://pki.example.com/ca.crl'))
    assert 'cabf.serverauth.crldp_dpname_prohibited_uri_scheme' in _codes(refusal)
    assert '7.1.2.11.2' in _sections(refusal)


def test_x10_a_subscriber_ski_is_a_notice_not_a_refusal(signer):
    from services.cabf import collect_notices
    with collect_notices() as notices:
        _leaf(signer, extra=[(x509.SubjectKeyIdentifier(b'\x02' * 20), False)]).sign(signer['key'], _digest(signer))
    assert signer['spy'].signed == 1 and any('7.1.2.11.4' in n for n in notices), notices


# ---- N: names ------------------------------------------------------------------------------

@pytest.mark.parametrize('name', ['host.local', 'printer.internal', 'host'])
def test_n1_an_internal_name_is_refused(signer, name):
    refusal = _refused(signer, _leaf(signer, san=[x509.DNSName(name)]))
    assert 'cabf.internal_domain_name' in _codes(refusal) and '4.2.2' in _sections(refusal)


@pytest.mark.parametrize('name,single', [
    ('host', True), ('host.', True), ('*.host', True), ('*.*.host', True), ('.host', True),
    ('example.com', False), ('*.example.com', False), ('*.*.example.com', False), ('example.com.', False),
])
def test_n1_one_label_is_read_past_the_leading_wildcards(name, single):
    from services.cabf.names import is_single_label
    assert is_single_label(name) is single


@pytest.mark.parametrize('address', ['10.0.0.1', '192.0.2.1', '::1', 'fc00::1', '100.64.0.1'])
def test_n2_a_reserved_address_is_refused(signer, address):
    refusal = _refused(signer, _leaf(signer, san=[x509.IPAddress(ipaddress.ip_address(address))]))
    assert 'cabf.internal_ip_address' in _codes(refusal)


def test_n3_a_reverse_zone_name_is_refused(signer):
    refusal = _refused(signer, _leaf(signer, san=[x509.DNSName('1.0.0.127.in-addr.arpa')]))
    assert 'cabf.serverauth.ip_reverse_zone_domain_name_present' in _codes(refusal)


@pytest.mark.parametrize('name,code', [
    ('www.example.com.', 'invalid_dnsname_syntax'),
    ('a..example.com', 'invalid_dnsname_syntax'),
    ('ab--c.example.com', 'dnsname_contains_prohibited_reserved_label'),
], ids=['trailing-dot', 'empty-label', 'reserved-label'])
def test_n4_name_syntax(signer, name, code):
    refusal = _refused(signer, _leaf(signer, san=[x509.DNSName(name)]))
    assert any(code in c for c in _codes(refusal)) and '7.1.2.7.12' in _sections(refusal)


# ---- BR 7.1.2: certificates the Baseline Requirements have no profile for ------------------------

@pytest.mark.parametrize('eku', [(EKU.TIME_STAMPING,), (EKU.EMAIL_PROTECTION,), (EKU.CLIENT_AUTH,), None],
                         ids=['tsa-signer', 'smime', 'mtls-client', 'est-keygen-no-eku'])
def test_a7_a_certificate_other_than_tls_server_is_refused(signer, eku):
    builder = _leaf(signer, drop=('eku',)) if eku is None else _leaf(signer, eku=eku)
    refusal = _refused(signer, builder)
    assert 'cabf.not_tls_server_certificate' in _codes(refusal) and '7.1.2' in _sections(refusal)


def test_k7_a_key_ucm_generated_is_refused_for_tls(signer):
    from services.cabf import ucm_generated_keys
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    with ucm_generated_keys(leaf_key.public_key()):
        refusal = _refused(signer, _leaf(signer, key=leaf_key))
    assert _codes(refusal) == {'cabf.ca_generated_key'} and '6.1.1.3' in _sections(refusal)
    _leaf(signer, key=leaf_key).sign(signer['key'], _digest(signer))  # outside the block: a key sent by CSR


def test_a_missing_linter_refuses(signer, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_pkilint(name, *args, **kwargs):
        if name.startswith('pkilint'):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', no_pkilint)
    assert 'cabf.lint_unavailable' in _codes(_refused(signer, _leaf(signer)))
