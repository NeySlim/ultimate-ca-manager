"""Reading a CSR's extensions when its BasicConstraints is malformed the Windows way."""
import asn1crypto.core
import asn1crypto.csr
import asn1crypto.x509
from cryptography import x509
from cryptography.hazmat.primitives import serialization

# PKCS#9 extensionRequest, and Microsoft's own attribute for the same set
_EXTENSION_ATTRIBUTES = ('extension_request', '1.3.6.1.4.1.311.2.1.14')


class _ExtensionSets(asn1crypto.core.SetOf):
    _child_spec = asn1crypto.x509.Extensions


def csr_extensions(csr: x509.CertificateSigningRequest) -> x509.Extensions:
    """The CSR's extensions, with BasicConstraints CA:FALSE plus a path length
    read as a plain end-entity constraint. The issuing paths set their own
    BasicConstraints, so nothing of that value is ever copied."""
    try:
        return csr.extensions
    except ValueError as exc:
        if 'path_length' not in str(exc):
            raise
    request = asn1crypto.csr.CertificationRequest.load(
        csr.public_bytes(serialization.Encoding.DER)
    )
    info = request['certification_request_info']
    attributes = []
    for attribute in info['attributes']:
        kind = attribute['type'].native
        if kind not in _EXTENSION_ATTRIBUTES:
            attributes.append(attribute)
            continue
        values = []
        sets = attribute['values']
        if isinstance(sets, asn1crypto.core.Any):
            # asn1crypto knows no spec for Microsoft's attribute
            sets = _ExtensionSets.load(sets.dump())
        for extension_set in sets:
            extensions = []
            for extension in extension_set:
                if extension['extn_id'].native == 'basic_constraints':
                    extension = asn1crypto.x509.Extension({
                        'extn_id': 'basic_constraints',
                        'critical': extension['critical'].native,
                        'extn_value': asn1crypto.x509.BasicConstraints({'ca': False}),
                    })
                extensions.append(extension)
            values.append(asn1crypto.x509.Extensions(extensions))
        attributes.append(asn1crypto.csr.CRIAttribute({
            'type': 'extension_request', 'values': values,
        }))
    info['attributes'] = asn1crypto.csr.CRIAttributes(attributes)
    # The signature no longer covers the info: this copy is read for its
    # extensions only, proof of possession was checked on the original.
    return x509.load_der_x509_csr(request.dump()).extensions


EMPTY_SAN = 'The CSR asks for an empty subjectAltName, which RFC 5280 section 4.2.1.6 forbids'
_SAN_OID = '2.5.29.17'
UNREADABLE_REQUEST = ("The CSR's extensionRequest attribute cannot be read: "
                      'it must hold the Extensions of RFC 2985 section 5.4.2')
UNSUPPORTED_NAME = 'The CSR asks for an x400Address or ediPartyName name, which UCM cannot issue'


def _requested_raw(request) -> list:
    """The extensions a CSR requests, as asn1crypto reads them (no value parsed)."""
    found = []
    for attribute in request['certification_request_info']['attributes']:
        if attribute['type'].native not in _EXTENSION_ATTRIBUTES:
            continue
        sets = attribute['values']
        if isinstance(sets, asn1crypto.core.Any):
            sets = _ExtensionSets.load(sets.dump())
        for extension_set in sets:
            found.extend(extension_set)
    return found


def _tlv(tag: int, body: bytes) -> bytes:
    n = len(body)
    length = bytes([n]) if n < 0x80 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes(
        (n.bit_length() + 7) // 8, 'big')
    return bytes([tag]) + length + body


_EXTENSION_REQUEST_OID = asn1crypto.core.ObjectIdentifier('1.2.840.113549.1.9.14').dump()


def _alone(request, extension) -> bytes:
    """The request with *extension* alone in its extensionRequest, every byte as sent:
    a re-encoding would drop what pyca refuses (trailing bytes, a long-form length)."""
    info = request['certification_request_info']
    attribute = _tlv(0x30, _EXTENSION_REQUEST_OID + _tlv(0x31, _tlv(0x30, extension.dump())))
    body = (info['version'].dump() + info['subject'].dump() + info['subject_pk_info'].dump()
            + _tlv(0xa0, attribute))
    return _tlv(0x30, _tlv(0x30, body) + request['signature_algorithm'].dump() + request['signature'].dump())


def _unreadable_name(request, raw) -> str:
    """Name of the first requested extension pyca cannot read on its own."""
    for extension in raw:
        if extension['extn_id'].dotted == '2.5.29.19':
            continue  # read the tolerant way by csr_extensions
        try:
            x509.load_der_x509_csr(_alone(request, extension)).extensions
        except (ValueError, x509.DuplicateExtension, x509.UnsupportedGeneralNameType):
            oid = x509.ObjectIdentifier(extension['extn_id'].dotted)
            return getattr(oid, '_name', None) or oid.dotted_string
    return 'requested'


def requested_extensions(csr: x509.CertificateSigningRequest) -> x509.Extensions:
    """csr_extensions for an issuance: an empty subjectAltName, read on the raw
    value, or an extension that cannot be read is refused (RequestRejected)."""
    from utils.request_names import RequestRejected
    try:
        request = asn1crypto.csr.CertificationRequest.load(csr.public_bytes(serialization.Encoding.DER))
        raw = _requested_raw(request)
        empty_san = any(e['extn_id'].dotted == _SAN_OID and e['extn_value'].contents == b'\x30\x00'
                        for e in raw)
    except (ValueError, TypeError) as exc:
        raise RequestRejected(UNREADABLE_REQUEST) from exc
    if empty_san:
        raise RequestRejected(EMPTY_SAN)
    try:
        return csr_extensions(csr)
    except x509.DuplicateExtension as exc:
        oid = exc.oid
        raise RequestRejected(f"The CSR asks for the {getattr(oid, '_name', None) or oid.dotted_string} "
                              'extension twice, which RFC 5280 section 4.2 forbids') from exc
    except x509.UnsupportedGeneralNameType as exc:
        raise RequestRejected(UNSUPPORTED_NAME) from exc
    except ValueError:
        name = _unreadable_name(request, raw)
    raise RequestRejected(f"The CSR's {name} extension cannot be read: "
                          'its encoding does not follow RFC 5280 section 4.2')


def requested_san(csr: x509.CertificateSigningRequest) -> list:
    """The subjectAltName entries a CSR asks for, its other extensions unread: [] without one or
    with an empty one, RequestRejected when it cannot be read."""
    from utils.request_names import RequestRejected
    try:
        request = asn1crypto.csr.CertificationRequest.load(csr.public_bytes(serialization.Encoding.DER))
        found = [e for e in _requested_raw(request) if e['extn_id'].dotted == _SAN_OID]
        names = []
        for extension in found:
            if extension['extn_value'].contents != b'\x30\x00':
                names += x509.load_der_x509_csr(_alone(request, extension)).extensions[0].value
        return names
    except (ValueError, TypeError, x509.DuplicateExtension) as exc:
        raise RequestRejected("The CSR's subjectAltName cannot be read") from exc
    except x509.UnsupportedGeneralNameType as exc:
        raise RequestRejected(UNSUPPORTED_NAME) from exc


def extensions_of(cert_or_csr) -> x509.Extensions:
    """Extensions of a certificate, or of a CSR read the tolerant way."""
    if isinstance(cert_or_csr, x509.CertificateSigningRequest):
        return csr_extensions(cert_or_csr)
    return cert_or_csr.extensions
