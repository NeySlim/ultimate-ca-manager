"""Key-algorithm-aware KeyUsage for certificates, leaf and sub-CA (#327).

keyEncipherment and dataEncipherment describe RSA key transport: the
certified public key encrypts a symmetric key (or data) directly. No other
key type UCM issues for can do that. RFC 5480 §3 restricts an id-ecPublicKey
end-entity certificate to digitalSignature, nonRepudiation and keyAgreement
(encipherOnly/decipherOnly only under keyAgreement); RFC 8410 §5 and
RFC 9881 §5 restrict Ed25519/Ed448 and ML-DSA to the signature bits.
An RSA key in turn never carries keyAgreement, encipherOnly or decipherOnly
(RFC 3279 §2.3.1).

UCM's leaf profiles were written with RSA in mind and asserted
keyEncipherment on every server-class certificate whatever the key, so an
ECDSA leaf carried a bit it cannot honour unless a template with the bit
deselected was used, which an ACME order (no template to select) could not
do, and certificate linters flagged the result. Every leaf issuance path
(issue form, approval workflow, Sign CSR, ACME, EST, SCEP, WSTEP) now routes
its KeyUsage through this module, so the same key gets the same bits
whichever way it arrives, with no configuration needed.
"""
from typing import Iterable, Optional

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, ExtensionOID


def key_usage_for_key(
    public_key,
    usage: x509.KeyUsage,
    ekus: Optional[Iterable[x509.ObjectIdentifier]] = None,
) -> x509.KeyUsage:
    """Return *usage* with the bits *public_key*'s algorithm cannot honour cleared.

    An RSA key loses keyAgreement, encipherOnly and decipherOnly (RFC 3279
    §2.3.1: RSA transports keys, it does not agree on them). An EC key loses keyEncipherment and
    dataEncipherment; when the certificate is an S/MIME one (emailProtection
    in *ekus*) that encryption intent is kept as keyAgreement instead, which
    is how an EC key encrypts in CMS (ECDH, RFC 5753 §3.1) and the bit
    S/MIME clients such as NSS require on an EC recipient certificate.
    Any other key type (Ed25519, Ed448, ML-DSA) keeps only the signature bits.
    digitalSignature is set when no other bit is left (RFC 5280 §4.2.1.3).
    """
    if isinstance(public_key, rsa.RSAPublicKey):
        if not usage.key_agreement:
            return usage
        return x509.KeyUsage(
            digital_signature=usage.digital_signature or not (
                usage.content_commitment or usage.key_encipherment or usage.data_encipherment
                or usage.key_cert_sign or usage.crl_sign),
            content_commitment=usage.content_commitment,
            key_encipherment=usage.key_encipherment,
            data_encipherment=usage.data_encipherment,
            key_agreement=False,
            key_cert_sign=usage.key_cert_sign,
            crl_sign=usage.crl_sign,
            encipher_only=False,
            decipher_only=False,
        )

    wants_encryption = usage.key_encipherment or usage.data_encipherment
    key_agreement = usage.key_agreement
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        if wants_encryption and ExtendedKeyUsageOID.EMAIL_PROTECTION in set(ekus or ()):
            key_agreement = True
    else:
        key_agreement = False

    # encipherOnly/decipherOnly are only readable (and only meaningful) when
    # keyAgreement was set on the source usage.
    encipher_only = decipher_only = False
    if key_agreement and usage.key_agreement:
        encipher_only, decipher_only = usage.encipher_only, usage.decipher_only

    # RFC 5280 §4.2.1.3: at least one bit; a usage that only asked to encrypt signs instead
    digital_signature = usage.digital_signature or not (
        usage.content_commitment or key_agreement or usage.key_cert_sign or usage.crl_sign)
    return x509.KeyUsage(
        digital_signature=digital_signature,
        content_commitment=usage.content_commitment,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=key_agreement,
        key_cert_sign=usage.key_cert_sign,
        crl_sign=usage.crl_sign,
        encipher_only=encipher_only,
        decipher_only=decipher_only,
    )


# RFC 5280 §4.2.1.3 names of the bits an end-entity certificate may carry -> KeyUsage flag
_LEAF_KU_FLAGS = {
    'digitalsignature': 'digital_signature', 'nonrepudiation': 'content_commitment',
    'contentcommitment': 'content_commitment', 'keyencipherment': 'key_encipherment',
    'dataencipherment': 'data_encipherment', 'keyagreement': 'key_agreement',
    'encipheronly': 'encipher_only', 'decipheronly': 'decipher_only',
}
_CA_KU_NAMES = {'keycertsign': 'keyCertSign', 'crlsign': 'cRLSign'}
# Bits a template's key_usage may set (encipherOnly/decipherOnly never came from one)
_TEMPLATE_KU_FLAGS = {k: v for k, v in _LEAF_KU_FLAGS.items() if v not in ('encipher_only', 'decipher_only')}


def no_key_usage_bits() -> dict:
    """Every KeyUsage flag False: the base that requested or inherited flags overlay."""
    return dict(digital_signature=False, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=False, crl_sign=False,
                encipher_only=False, decipher_only=False)


def requested_key_usage(raw) -> Optional[dict]:
    """KeyUsage flags of a request's ``key_usage`` list, None when absent or empty.

    Raises ValueError for a value that is not a list of RFC 5280 names, for the
    CA bits (§4.2.1.3, §4.2.1.9: never on an end entity) and for encipherOnly or
    decipherOnly without keyAgreement, whose meaning is then undefined.
    """
    if raw is None or raw == []:
        return None
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise ValueError('key_usage must be a list of key usage names')
    flags = no_key_usage_bits()
    for name in raw:
        key = name.strip().lower()
        if key in _CA_KU_NAMES:
            raise ValueError(f'key_usage: {_CA_KU_NAMES[key]} is a CA key usage, '
                             'which an end-entity certificate cannot carry (RFC 5280 §4.2.1.3)')
        if key not in _LEAF_KU_FLAGS:
            raise ValueError(f'key_usage: unknown key usage {name!r}')
        flags[_LEAF_KU_FLAGS[key]] = True
    if (flags['encipher_only'] or flags['decipher_only']) and not flags['key_agreement']:
        raise ValueError('key_usage: encipherOnly and decipherOnly require keyAgreement (RFC 5280 §4.2.1.3)')
    return flags


def requested_key_usage_names(flags: dict) -> list:
    """The canonical names of *flags*, as stored with a request awaiting approval."""
    names = {'digital_signature': 'digitalSignature', 'content_commitment': 'nonRepudiation',
             'key_encipherment': 'keyEncipherment', 'data_encipherment': 'dataEncipherment',
             'key_agreement': 'keyAgreement', 'encipher_only': 'encipherOnly', 'decipher_only': 'decipherOnly'}
    return [name for flag, name in names.items() if flags.get(flag)]


def template_key_usage_flags(profile_ku: dict, tpl_ext) -> dict:
    """The template's key_usage as flags, else *profile_ku* itself (the same object).

    keyCertSign and cRLSign are never taken from a template onto a leaf; a list
    naming no leaf bit leaves the profile in place.
    """
    tpl_ku = tpl_ext.get('key_usage') if isinstance(tpl_ext, dict) else None
    if not isinstance(tpl_ku, list) or not tpl_ku:
        return profile_ku
    mapped = dict.fromkeys(profile_ku, False)
    for name in tpl_ku:
        flag = _TEMPLATE_KU_FLAGS.get(str(name).lower())
        if flag:
            mapped[flag] = True
    return mapped if any(mapped.values()) else profile_ku


_ENCRYPTION_BITS = (('key_encipherment', 'keyEncipherment'), ('data_encipherment', 'dataEncipherment'),
                    ('key_agreement', 'keyAgreement'))


def key_usage_notice(public_key, asked: x509.KeyUsage, granted: x509.KeyUsage) -> Optional[str]:
    """Notice naming the encryption bits *asked* had and *granted* lost, None when none was lost.
    An encryption intent kept as keyAgreement (S/MIME on EC) is not a loss."""
    from utils import key_algorithms, notices
    kept_as_agreement = granted.key_agreement and not asked.key_agreement
    dropped = [name for attr, name in _ENCRYPTION_BITS
               if getattr(asked, attr) and not getattr(granted, attr)
               and not (kept_as_agreement and attr != 'key_agreement')]
    # encipherOnly/decipherOnly are read only under keyAgreement and go with it
    if asked.key_agreement and not granted.key_agreement:
        dropped += [name for attr, name in (('encipher_only', 'encipherOnly'), ('decipher_only', 'decipherOnly'))
                    if getattr(asked, attr)]
    if not dropped:
        return None
    label = key_algorithms.label_for_public_key(public_key) or type(public_key).__name__
    return notices.key_usage_dropped(
        dropped, label, key_algorithms.family_for_public_key(public_key),
        signature_added=granted.digital_signature and not asked.digital_signature)


def builder_key_usage(builder: x509.CertificateBuilder) -> Optional[x509.KeyUsage]:
    return next((e.value for e in builder._extensions if e.oid == ExtensionOID.KEY_USAGE), None)


def constrain_builder_key_usage(
    builder: x509.CertificateBuilder,
) -> x509.CertificateBuilder:
    """Apply :func:`key_usage_for_key` to the KeyUsage already on *builder*.

    For the CSR-driven paths (sign_csr, SCEP), where the KeyUsage is settled
    before the ExtendedKeyUsage is known. CertificateBuilder is immutable and
    cannot swap an extension, so a changed KeyUsage means rebuilding the
    builder with the same fields, the way sign_csr already does when it
    re-merges EKUs. A builder without a KeyUsage, or whose KeyUsage needs no
    change, is returned as is.
    """
    ku_ext = next(
        (e for e in builder._extensions if e.oid == ExtensionOID.KEY_USAGE), None
    )
    if ku_ext is None:
        return builder
    eku_ext = next(
        (e for e in builder._extensions if e.oid == ExtensionOID.EXTENDED_KEY_USAGE),
        None,
    )
    fixed = key_usage_for_key(
        builder._public_key, ku_ext.value, eku_ext.value if eku_ext else None
    )
    if fixed == ku_ext.value:
        return builder

    rebuilt = (
        x509.CertificateBuilder()
        .subject_name(builder._subject_name)
        .issuer_name(builder._issuer_name)
        .public_key(builder._public_key)
        .serial_number(builder._serial_number)
        .not_valid_before(builder._not_valid_before)
        .not_valid_after(builder._not_valid_after)
    )
    for ext in builder._extensions:
        value = fixed if ext.oid == ExtensionOID.KEY_USAGE else ext.value
        rebuilt = rebuilt.add_extension(value, ext.critical)
    return rebuilt
