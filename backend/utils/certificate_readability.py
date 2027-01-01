"""Refusal of a certificate that does not load as DER, or loads but whose extensions cannot be read."""
import re
from typing import Optional

from cryptography import x509

CANNOT_IMPORT = 'The certificate cannot be imported: '
# Thousands of names fit; also the limit of a CSR
MAX_CERTIFICATE_BYTES = 128 * 1024
TOO_LARGE = f'it takes more than {MAX_CERTIFICATE_BYTES // 1024} KB'
# pyca's ASN.1 error: ParseError { kind: X { ... }, location: ["Type::field", ..., 0, 2] }
_PARSE_ERROR = re.compile(r'ParseError \{ kind: (\w+)(?:.*?location: \[([^\]]*)\])?')
_LOCATION_FIELD = re.compile(r'"(\w+)::(\w+)"')
# pyca's field names, as RFC 5280 4.1 names them
_RFC5280_FIELDS = {
    'Certificate::tbs_cert': 'tbsCertificate', 'Certificate::signature_alg': 'signatureAlgorithm',
    'Certificate::signature': 'signatureValue', 'TbsCertificate::signature_alg': 'signature',
    'TbsCertificate::serial': 'serialNumber', 'TbsCertificate::spki': 'subjectPublicKeyInfo',
    'TbsCertificate::raw_extensions': 'extensions', 'TbsCertificate::issuer_unique_id': 'issuerUniqueID',
    'TbsCertificate::subject_unique_id': 'subjectUniqueID', 'Validity::not_before': 'notBefore',
    'Validity::not_after': 'notAfter',
}

# pyca's ParseError kinds: a DER-only rule broken, or an element missing or of another type
_DER_KINDS = frozenset({'InvalidSetOrdering', 'EncodedDefault', 'InvalidLength', 'InvalidValue', 'ExtraData'})
_STRUCTURE_KINDS = frozenset({'UnexpectedTag', 'ShortData'})
# A constructed string type: BER allows it, DER does not (X.690 10.2)
_CONSTRUCTED_STRING = re.compile(r'actual: Tag \{ value: (3|4|12|18|19|20|21|22|25|26|27|28|30), '
                                 r'constructed: true, class: Universal \}')


class UnreadableCertificate(ValueError):
    """The certificate is not DER, is not a certificate, or its extensions cannot be read: the message names the defect."""


def not_der_reason(exc, labelled: bool = True) -> Optional[str]:
    """Why pyca refused a certificate's encoding, read from its ASN.1 ParseError; None for any other
    error. Only an encoding rule DER adds to BER is "not DER"; an unexpected or missing element says
    the bytes are another structure: "not a certificate" in a CERTIFICATE block, None outside one."""
    match = _PARSE_ERROR.search(str(exc))
    if not match:
        return None
    kind = match.group(1)
    if kind == 'UnexpectedTag' and _CONSTRUCTED_STRING.search(str(exc)):
        kind = 'ConstructedString'
        prefix = 'not DER'
    elif kind in _STRUCTURE_KINDS:
        prefix = 'not a certificate' if labelled else None
    elif kind in _DER_KINDS:
        prefix = 'not DER'
        if not labelled and kind != 'ExtraData' and '"TbsCertificate::' not in (match.group(2) or ''):
            prefix = None
    else:
        prefix = None
    if prefix is None:
        return None
    fields = _LOCATION_FIELD.findall(match.group(2) or '')
    field = None
    if fields:  # the deepest field of the certificate's own structure
        x509_fields = [(t, f) for t, f in fields if t in ('Certificate', 'TbsCertificate', 'Validity')]
        t, f = (x509_fields or fields)[-1]
        field = _RFC5280_FIELDS.get(f'{t}::{f}', f.removeprefix('raw_'))
    if kind == 'InvalidSetOrdering' and field in ('issuer', 'subject'):
        return (f'not DER: the attributes of a multi-valued RDN in its {field} are not in DER order '
                '(X.690 11.6); the tool that made it must be fixed or the certificate regenerated')
    words = re.sub(r'(?<!^)(?=[A-Z])', ' ', kind).lower()
    return f'{prefix}: {words} at {field}' if field else f'{prefix}: {words}'


def load_certificate(data: bytes, der: bool = False):
    """The certificate in *data* (PEM, or DER when *der*); one that is not DER, or a CERTIFICATE block holding
    another structure, raises UnreadableCertificate naming the defect; any other failure is pyca's own error."""
    try:
        return (x509.load_der_x509_certificate if der else x509.load_pem_x509_certificate)(data)
    except ValueError as e:
        raise_if_not_der(e, labelled=not der)
        raise


def raise_if_not_der(exc, labelled: bool = True) -> None:
    """Raise UnreadableCertificate when *exc* is pyca's refusal of an encoding that is not DER, or of a
    CERTIFICATE block that holds another structure."""
    reason = not_der_reason(exc, labelled)
    if reason:
        raise UnreadableCertificate(CANNOT_IMPORT + reason) from exc


def require_readable_extensions(cert):
    """Raise UnreadableCertificate when *cert* repeats an extension (RFC 5280 4.2), carries a malformed one or is
    larger than MAX_CERTIFICATE_BYTES: what is stored is read again by every page that lists it."""
    if len(cert.tbs_certificate_bytes) > MAX_CERTIFICATE_BYTES:
        raise UnreadableCertificate(CANNOT_IMPORT + TOO_LARGE)
    try:
        cert.extensions
    except x509.DuplicateExtension as e:
        name = getattr(e.oid, '_name', None)
        label = f'{name} ({e.oid.dotted_string})' if name and name != 'Unknown OID' else e.oid.dotted_string
        raise UnreadableCertificate(
            f'The certificate cannot be imported: its {label} extension appears more than once '
            '(RFC 5280 section 4.2)') from e
    except Exception as e:  # noqa: BLE001  # ValueError, UnsupportedGeneralNameType: the extension does not decode
        raise UnreadableCertificate(
            'The certificate cannot be imported: one of its extensions is malformed') from e
    return cert


def stored_pem_refusal(encoded_crt):
    """The refusal of a base64-encoded PEM certificate (an OPNsense row) whose extensions cannot be read, else None."""
    import base64
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(encoded_crt or ''))
    except Exception:  # noqa: BLE001  # a certificate that does not load is not this check's to refuse
        return None
    try:
        require_readable_extensions(cert)
    except UnreadableCertificate as e:
        return str(e)
    return None
