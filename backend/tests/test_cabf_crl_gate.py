"""The gated key of a CA in CA/Browser Forum mode signs a CRL only as BR 7.2 allows it (#483).

A conform CRL is signed once and ``lint_crl --profile BR`` finds no error in it; a refused one
names the requirement and the CA's real key, under the gate, signs nothing.
"""
import base64
import datetime
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from services.cabf import lint
from services.cabf.errors import CabfRefused
from services.cabf.gate import gate_ca_key

NOW = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


class Spy:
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


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, 'US'),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Example Org'),
                      x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ca_row(key, issuer_key=None):
    """A CA row in the mode: a root signing itself, or a subordinate *issuer_key* signed."""
    subject = _name('Example Sub' if issuer_key else 'Example Root')
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (x509.CertificateBuilder().subject_name(subject)
            .issuer_name(_name('Example Root') if issuer_key else subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(NOW - datetime.timedelta(days=1))
            .not_valid_after(NOW + datetime.timedelta(days=3700))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(ski, critical=False)
            .sign(issuer_key or key, hashes.SHA256()))
    crt = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
    return SimpleNamespace(cabf_mode=True, crt=crt, descr='test CA'), subject, ski


@pytest.fixture(params=['ec', 'rsa'])
def make_key(request):
    return lambda: (ec.generate_private_key(ec.SECP256R1()) if request.param == 'ec'
                    else rsa.generate_private_key(65537, 2048))


def _signer(make_key, root=False):
    key = make_key()
    row, subject, ski = _ca_row(key, None if root else make_key())
    spy = (SpyEC if isinstance(key, ec.EllipticCurvePrivateKey) else SpyRSA)(key)
    return {'spy': spy, 'key': gate_ca_key(row, spy), 'subject': subject, 'ski': ski}


def _crl(signer, *, days=7, reason=x509.ReasonFlags.key_compromise, entry_extra=(), extra=(), aki=None,
         issuer=None, drop=()):
    builder = (x509.CertificateRevocationListBuilder().issuer_name(issuer or signer['subject'])
               .last_update(NOW).next_update(NOW + datetime.timedelta(days=days)))
    entry = x509.RevokedCertificateBuilder().serial_number(x509.random_serial_number()).revocation_date(NOW)
    if reason is not None:
        entry = entry.add_extension(x509.CRLReason(reason), critical=False)
    for value in entry_extra:
        entry = entry.add_extension(value, critical=False)
    builder = builder.add_revoked_certificate(entry.build())
    exts = {'number': x509.CRLNumber(7),
            'aki': aki or x509.AuthorityKeyIdentifier(signer['ski'].digest, None, None)}
    for name in drop:
        exts.pop(name)
    for value in [*exts.values(), *extra]:
        builder = builder.add_extension(value, critical=isinstance(value, x509.DeltaCRLIndicator))
    return builder.sign(signer['key'], hashes.SHA256())


def _refused(signer, **kwargs):
    with pytest.raises(CabfRefused) as exc:
        _crl(signer, **kwargs)
    assert signer['spy'].signed == 0
    return {v.code: v.section for v in exc.value.violations}


def test_a_conform_crl_is_signed_once_and_passes_the_linter(make_key):
    signer = _signer(make_key)
    crl = _crl(signer, days=10)
    assert signer['spy'].signed == 1
    errors, _ = lint.lint_crl(crl.public_bytes(serialization.Encoding.DER))
    assert errors == []


def test_a_crl_of_thirty_days_is_refused(make_key):
    """R2 (BR 7.2): nextUpdate at most 10 days after thisUpdate on a CRL of subscriber certificates."""
    assert 'cabf.crl_invalid_validity_period' in _refused(_signer(make_key), days=30)


def test_a_suspended_certificate_is_refused(make_key):
    """R4 (BR 7.2.2): the Repository never says a certificate is suspended."""
    codes = _refused(_signer(make_key), reason=x509.ReasonFlags.certificate_hold)
    assert codes['cabf.certificate_hold'] == '7.2.2'


@pytest.mark.parametrize('reason', [x509.ReasonFlags.ca_compromise, x509.ReasonFlags.aa_compromise,
                                    x509.ReasonFlags.unspecified], ids=lambda r: r.name)
def test_a_reason_outside_the_table_is_refused(make_key, reason):
    assert 'cabf.crl_prohibited_reason_code' in _refused(_signer(make_key), reason=reason)


@pytest.mark.parametrize('kwargs,code', [
    ({'entry_extra': [x509.InvalidityDate(NOW.replace(tzinfo=None))]}, 'cabf.crl_invalidity_date'),
    ({'entry_extra': [x509.CertificateIssuer([x509.DNSName('other.example.com')])]}, 'cabf.crl_indirect'),
    ({'extra': [x509.DeltaCRLIndicator(6)]}, 'cabf.crl_delta'),
    ({'extra': [x509.FreshestCRL([x509.DistributionPoint(
        [x509.UniformResourceIdentifier('http://pki.example.com/delta.crl')], None, None, None)])]},
     'cabf.crl_freshest_crl'),
    ({'aki': x509.AuthorityKeyIdentifier(b'\x01' * 20, None, None)}, 'cabf.crl_authority_key_identifier'),
    ({'drop': ['aki']}, 'cabf.crl_authority_key_identifier'),
    ({'issuer': _name('Somebody Else')}, 'cabf.crl_issuer_name_bytes'),
], ids=['invalidity-date', 'indirect', 'delta', 'freshest', 'aki-other', 'aki-absent', 'issuer'])
def test_what_the_mode_keeps_out_of_a_crl_is_refused(make_key, kwargs, code):
    """D12 and BR 7.2.2: no delta, freshestCRL or invalidityDate; AKI is the CA's SKI."""
    assert code in _refused(_signer(make_key), **kwargs)


def test_a_root_signs_an_arl_of_twelve_months_with_ca_compromise(make_key):
    """BR 4.9.7, 7.2: a CA that certifies CAs only publishes for 12 months, cACompromise allowed."""
    signer = _signer(make_key, root=True)
    crl = _crl(signer, days=365, reason=x509.ReasonFlags.ca_compromise)
    assert signer['spy'].signed == 1
    assert lint.lint_crl(crl.public_bytes(serialization.Encoding.DER), authority_only=True)[0] == []
    assert 'cabf.arl_invalid_validity_period' in _refused(_signer(make_key, root=True), days=366)


def test_bytes_that_are_neither_certificate_nor_crl_are_signed_as_they_are():
    key = ec.generate_private_key(ec.SECP256R1())
    row, _, _ = _ca_row(key)
    spy = SpyEC(key)
    gate_ca_key(row, spy).sign(b'\x31\x03\x02\x01\x01', ec.ECDSA(hashes.SHA256()))
    assert spy.signed == 1
