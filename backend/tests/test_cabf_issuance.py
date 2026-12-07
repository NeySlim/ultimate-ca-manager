"""CA/Browser Forum mode (#483): what the gate checks beyond the bytes it signs.

The clock (BR 7.1.2.7, 7.1.2.10.1), who commands a root and what it signs (BR 4.3.1.1, 6.1.7), the
closed list of subscriber extensions (BR 7.1.2.11.5), onion names (BR Appendix B), compromised keys
(BR 6.1.1.3) and CAA (BR 4.2.2.1, no tolerance of a lookup failure). Each refusal leaves the CA's real key unused.
"""
import datetime
import uuid

import dns.exception
import dns.resolver
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID as EKU, NameOID

from services.cabf import checks
from services.cabf.gate import gate
from tests.test_cabf_gate import (  # noqa: F401 - fixtures
    CA_NAME, NOW, SpyEC, _ca, _codes, _leaf, _refused, _sections, frozen, signer,
)


class _CAA:
    def __init__(self, tag='issue', value='other-ca.example', flags=0):
        self.flags, self.tag, self.value = flags, tag.encode(), value.encode()


@pytest.fixture
def caa(monkeypatch):
    """The DNS as a dict of zone -> CAA records; an exception instance is raised for that zone."""
    zones = {}

    def resolve(name, rdtype):
        assert rdtype == 'CAA'
        records = zones.get(str(name).rstrip('.'))
        if records is None:
            raise dns.resolver.NXDOMAIN()
        if isinstance(records, Exception):
            raise records
        return records
    monkeypatch.setattr(dns.resolver, 'resolve', resolve)
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', lambda: ['ucm.example.com'])
    return zones


def _root_signer(frozen):
    key = ec.generate_private_key(ec.SECP256R1())
    cert, ski = _ca(key)
    facts = checks.IssuerFacts.of_certificate(cert)
    spy = SpyEC(key)
    return {'spy': spy, 'ski': ski,
            'key': gate(spy, checks.IssuerFacts(facts.subject_der, facts.ski, root=True), 'root')}


def _sub_ca(signer, not_before=None):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example Org'),
                      x509.NameAttribute(NameOID.COMMON_NAME, 'Example Sub')])
    return (x509.CertificateBuilder().subject_name(name).issuer_name(CA_NAME).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(not_before or NOW - datetime.timedelta(minutes=15))
            .not_valid_after(NOW + datetime.timedelta(days=1800))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, True, True, False, False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier(signer['ski'].digest, None, None), critical=False)
            .add_extension(x509.ExtendedKeyUsage([EKU.SERVER_AUTH]), critical=False)
            .add_extension(x509.CertificatePolicies([x509.PolicyInformation(
                x509.ObjectIdentifier('2.5.29.32.0'), None)]), critical=False)
            .add_extension(x509.CRLDistributionPoints([x509.DistributionPoint(
                [x509.UniformResourceIdentifier('http://pki.example.com/ca.crl')], None, None, None)]),
                critical=False))


# ---- B4, B5: notBefore against the signature ----------------------------------------------

@pytest.mark.parametrize('shift', [datetime.timedelta(days=3), -datetime.timedelta(days=3)], ids=['ahead', 'behind'])
def test_b4_a_subscriber_not_before_beyond_48_hours_is_refused(signer, shift):
    refusal = _refused(signer, _leaf(signer, not_before=NOW + shift))
    assert 'cabf.not_before_window' in _codes(refusal) and '7.1.2.7' in _sections(refusal)
    _leaf(signer, not_before=NOW + datetime.timedelta(hours=47)).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


def test_b5_a_ca_certificate_dated_after_its_signature_is_refused(signer):
    refusal = _refused(signer, _sub_ca(signer, not_before=NOW + datetime.timedelta(hours=1)))
    assert 'cabf.not_before_after_signing' in _codes(refusal) and '7.1.2.10.1' in _sections(refusal)


# ---- BR 7.1.2.11.5, Appendix B: extensions and onion names ---------------------------------------------------

@pytest.mark.parametrize('oid', [
    '1.2.3.4.5',  # a template's free extension
    '1.3.6.1.4.1.311.21.7',  # Microsoft certificate template
    '1.3.6.1.4.1.311.25.2',  # Microsoft SID
    '2.5.29.56',  # noRevAvail (RFC 9608)
    '1.3.6.1.5.5.7.1.36',  # RFC 9763 relatedCertificate
], ids=['free', 'ms-template', 'ms-sid', 'norevavail', 'rfc9763'])
def test_d5_an_extension_outside_the_subscriber_profile_is_refused(signer, oid):
    extension = (x509.MSCertificateTemplate(x509.ObjectIdentifier('1.2.3.4'), None, None)
                 if oid == '1.3.6.1.4.1.311.21.7'
                 else x509.UnrecognizedExtension(x509.ObjectIdentifier(oid), b'\x05\x00'))
    refusal = _refused(signer, _leaf(signer, extra=[(extension, False)]))
    assert 'cabf.extension_not_allowed' in _codes(refusal) and '7.1.2.11.5' in _sections(refusal)


def test_d5_tls_feature_stays_allowed(signer):
    _leaf(signer, extra=[(x509.TLSFeature([x509.TLSFeatureType.status_request]), False)]).sign(
        signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


def test_n5_an_onion_name_is_refused(signer):
    onion = 'pg6mmjiyjmcrsslvykfwnntlaru7p5svn6y2ymmju6nubxndf4pscryd.onion'
    refusal = _refused(signer, _leaf(signer, san=[x509.DNSName(onion)]))
    assert 'cabf.onion_name' in _codes(refusal) and '7.1.2.7.12' in _sections(refusal)


# ---- BR 4.3.1.1, 6.1.7: a root -----------------------------------------------------------------------

def test_e5_a_root_never_signs_a_subscriber_certificate(app, frozen):
    signer = _root_signer(frozen)
    with app.test_request_context():
        from flask import g
        g.auth_method = 'session'
        refusal = _refused(signer, _leaf(signer))
    assert 'cabf.root_signs_subscriber' in _codes(refusal) and '6.1.7' in _sections(refusal)
    assert 'cabf.root_without_operator' not in _codes(refusal)


@pytest.mark.parametrize('auth_method', [None, 'api_key'], ids=['scheduler-or-protocol', 'api-key'])
def test_e4_a_root_signs_on_an_operator_session_only(app, frozen, auth_method):
    signer = _root_signer(frozen)
    with app.test_request_context():
        from flask import g
        if auth_method:
            g.auth_method = auth_method
        refusal = _refused(signer, _sub_ca(signer))
    assert 'cabf.root_without_operator' in _codes(refusal) and '4.3.1.1' in _sections(refusal)
    # Outside any request: the scheduler
    assert 'cabf.root_without_operator' in _codes(_refused(signer, _sub_ca(signer)))
    with app.test_request_context():
        from flask import g
        g.auth_method = 'session'
        try:
            _sub_ca(signer).sign(signer['key'], hashes.SHA256())
        except Exception as exc:  # noqa: BLE001 - only the root rules matter here
            assert 'cabf.root_without_operator' not in _codes(exc)


# ---- BR 6.1.1.3, 4.2.2.1: with the database and the DNS ------------------------------------------------

def test_k6_a_key_revoked_as_compromised_is_refused(app, signer, caa):
    from models import db
    from models.compromised_key import CompromisedKeyRecord
    from utils.spki_digest import public_key_sha256
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        row = CompromisedKeyRecord(public_key_sha256=public_key_sha256(leaf_key.public_key()), source='local')
        db.session.add(row)
        db.session.commit()
        try:
            refusal = _refused(signer, _leaf(signer, key=leaf_key))
        finally:
            db.session.delete(row)
            db.session.commit()
    assert 'cabf.compromised_key' in _codes(refusal) and '6.1.1.3' in _sections(refusal)


@pytest.mark.parametrize('records', [
    [_CAA('issue', 'other-ca.example')],
    [_CAA('tbs', 'unknown', flags=128)],
    dns.resolver.NoNameservers(),
    dns.exception.Timeout(),
], ids=['other-ca', 'unknown-critical', 'servfail', 'timeout'])
def test_e1_caa_refuses_and_a_lookup_failure_never_permits(app, signer, caa, records):
    caa['example.com'] = records
    with app.app_context():
        refusal = _refused(signer, _leaf(signer))
    assert 'cabf.caa' in _codes(refusal) and '4.2.2.1' in _sections(refusal)


def test_e1_caa_naming_ucm_or_absent_permits(app, signer, caa, monkeypatch):
    monkeypatch.setattr('services.acme.caa_identities.configured_caa_identities', lambda: ['ucm.example.net'])
    caa['example.com'] = [_CAA('issue', 'ucm.example.net')]
    with app.app_context():
        _leaf(signer).sign(signer['key'], hashes.SHA256())
        _leaf(signer, san=[x509.DNSName(f'{uuid.uuid4().hex[:8]}.example.org')]).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 2


def test_e1_caa_checked_by_acme_is_not_checked_again(app, signer, caa):
    from services.cabf.context import caa_checked
    caa['example.com'] = dns.resolver.NoNameservers()
    with app.app_context(), caa_checked('WWW.example.com.'):
        _leaf(signer).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


def test_e1_the_lint_and_caa_see_the_same_certificate(app, signer, caa):
    """A conform certificate under the database: no finding beyond the allowed notices."""
    from services.cabf import lint
    with app.app_context():
        cert = _leaf(signer).sign(signer['key'], hashes.SHA256())
    errors, _notices = lint.lint(cert.public_bytes(serialization.Encoding.DER))
    assert errors == []


# ---- S: the subject of a subscriber certificate (pkilint, by validation type) --------------

def _name(*pairs):
    from cryptography.x509.name import _ASN1Type
    attrs = []
    for oid, value, *kind in pairs:
        attrs.append(x509.NameAttribute(oid, value, _type=kind[0]) if kind else x509.NameAttribute(oid, value))
    return x509.Name(attrs)


OV = '2.23.140.1.2.2'


@pytest.mark.parametrize('subject,policy,code', [
    (((NameOID.ORGANIZATION_NAME, 'Org'),), '2.23.140.1.2.1', 'cabf.serverauth.dv.unknown_attribute_present'),
    (((NameOID.ORGANIZATIONAL_UNIT_NAME, 'Unit'),), '2.23.140.1.2.1', 'cabf.serverauth.dv.unknown_attribute_present'),
    (((NameOID.COUNTRY_NAME, 'US'), (NameOID.ORGANIZATION_NAME, 'Org')), OV,
     'cabf.serverauth.subscriber_stateprovince_and_locality_missing'),
    (((NameOID.COUNTRY_NAME, 'US'), (NameOID.LOCALITY_NAME, 'City'), (NameOID.ORGANIZATION_NAME, 'Org'),
      (NameOID.ORGANIZATIONAL_UNIT_NAME, 'Unit')), OV, 'cabf.serverauth.ov.organizational_unit_name_attribute_present'),
    (((NameOID.COUNTRY_NAME, 'US'), (NameOID.LOCALITY_NAME, 'City'), (NameOID.ORGANIZATION_NAME, '.')), OV,
     'cabf.insignificant_attribute_value_present'),
    (((NameOID.COMMON_NAME, 'other.example.com'),), '2.23.140.1.2.1',
     'cabf.serverauth.subscriber_common_name_unknown_source'),
    (((NameOID.ORGANIZATION_NAME, 'Org'), (NameOID.COUNTRY_NAME, 'US'), (NameOID.LOCALITY_NAME, 'City')), OV,
     'cabf.serverauth.invalid_rdn_order'),
    (((NameOID.COUNTRY_NAME, 'ZZ'),), '2.23.140.1.2.1', 'cabf.invalid_country_code'),
], ids=['s1-dv-with-o', 's1-dv-with-ou', 's2-ov-without-l-st', 's2-ov-with-ou', 's5-o-is-a-dot', 's6-cn-not-in-san',
        's7-o-before-c', 's8-unknown-country'])
def test_s_the_subject_the_type_refuses(signer, subject, policy, code):
    refusal = _refused(signer, _leaf(signer, subject=_name(*subject), policies=(policy,)))
    assert code in _codes(refusal), refusal.violations


def test_s7_a_country_in_utf8_is_refused(signer):
    from cryptography.x509.name import _ASN1Type
    refusal = _refused(signer, _leaf(signer, subject=_name((NameOID.COUNTRY_NAME, 'US', _ASN1Type.UTF8String))))
    assert 'itu.invalid_asn1_syntax' in _codes(refusal)


def test_a5_an_ocsp_responder_without_nocheck_is_refused(signer):
    from cryptography.x509.oid import ExtendedKeyUsageOID
    key = ec.generate_private_key(ec.SECP256R1())
    builder = (x509.CertificateBuilder()
               .subject_name(_name((NameOID.COUNTRY_NAME, 'US'), (NameOID.ORGANIZATION_NAME, 'Org'),
                                   (NameOID.COMMON_NAME, 'OCSP')))
               .issuer_name(CA_NAME).public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(NOW - datetime.timedelta(minutes=15)).not_valid_after(NOW + datetime.timedelta(days=30))
               .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), True)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.OCSP_SIGNING]), False)
               .add_extension(x509.AuthorityKeyIdentifier(signer['ski'].digest, None, None), False)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False))
    refusal = _refused(signer, builder)
    assert 'cabf.serverauth.ocsp_responder.ocsp_nocheck_extension_absent' in _codes(refusal)
    builder.add_extension(x509.OCSPNoCheck(), False).sign(signer['key'], hashes.SHA256())
    assert signer['spy'].signed == 1


def test_the_reason_of_a_caa_refusal_and_of_an_invalid_name_is_a_param(monkeypatch):
    """The server's diagnosis travels as a value, for the interface to word the rest in its language."""
    import utils.caa_checker as caa_checker
    from services.acme import caa_identities
    from services.cabf import issuance, names
    monkeypatch.setattr(caa_identities, 'configured_caa_identities', lambda: ['ucm.example.net'])
    monkeypatch.setattr(caa_checker, 'check_caa', lambda name, issuers, fail_hard: (False, 'lookup timed out'))
    [caa] = issuance.caa_violations(['www.example.com'])
    assert caa.params == {'name': 'www.example.com', 'reason': 'lookup timed out'}
    [invalid] = [v for v in names.dns_name_violations('exämple.com') if v.code == 'cabf.invalid_dns_name']
    assert invalid.params['name'] == 'exämple.com' and invalid.params['reason']


def test_a_certificate_that_cannot_be_linted_carries_the_cause_as_a_param():
    from services.cabf import lint
    errors, _notices = lint.lint(b'not a certificate')
    [failed] = [e for e in errors if e.code == 'cabf.lint_failed']
    assert failed.params and failed.params['detail'], failed
