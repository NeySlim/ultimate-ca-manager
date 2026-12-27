"""
Shared X.509 certificate extension parser.
Used by certificate detail, CA detail, and discovery detail endpoints.
"""
import base64
import hashlib
import logging

from cryptography import x509
from cryptography.x509.oid import ExtensionOID
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ec, ed25519, ed448, dsa
from utils.foreign_algorithms import describe_public_key
from utils.key_facts import key_facts
from utils.signature_label import signature_algorithm_label
from utils.qc_statements import QC_STATEMENTS_OID, RESERVED_POLICY_NAMES, describe_qc_extension
from utils.custom_extensions import describe_other_extensions

# Extensions the sections of parse_certificate_extensions render
SHOWN_EXTENSION_OIDS = frozenset({
    ExtensionOID.BASIC_CONSTRAINTS, ExtensionOID.KEY_USAGE, ExtensionOID.EXTENDED_KEY_USAGE,
    ExtensionOID.SUBJECT_ALTERNATIVE_NAME, ExtensionOID.SUBJECT_KEY_IDENTIFIER,
    ExtensionOID.AUTHORITY_KEY_IDENTIFIER, ExtensionOID.CRL_DISTRIBUTION_POINTS,
    ExtensionOID.AUTHORITY_INFORMATION_ACCESS, ExtensionOID.CERTIFICATE_POLICIES,
    ExtensionOID.NAME_CONSTRAINTS, ExtensionOID.PRECERT_SIGNED_CERTIFICATE_TIMESTAMPS,
})

logger = logging.getLogger(__name__)

# Common EKU OID → human-readable name
EKU_NAMES = {
    '1.3.6.1.5.5.7.3.1': 'serverAuth',
    '1.3.6.1.5.5.7.3.2': 'clientAuth',
    '1.3.6.1.5.5.7.3.3': 'codeSigning',
    '1.3.6.1.5.5.7.3.4': 'emailProtection',
    '1.3.6.1.5.5.7.3.5': 'ipsecEndSystem',
    '1.3.6.1.5.5.7.3.6': 'ipsecTunnel',
    '1.3.6.1.5.5.7.3.7': 'ipsecUser',
    '1.3.6.1.5.5.7.3.8': 'timeStamping',
    '1.3.6.1.5.5.7.3.9': 'OCSPSigning',
    '1.3.6.1.5.5.8.2.2': 'iKEIntermediate',
    '1.3.6.1.5.2.3.4': 'id-pkinit-KPClientAuth',
    '1.3.6.1.5.2.3.5': 'id-pkinit-KPkdc',
    '1.3.6.1.4.1.311.10.3.1': 'msCTLSign',
    '1.3.6.1.4.1.311.10.3.3': 'msCodeSGC',
    '1.3.6.1.4.1.311.10.3.4': 'msEFS',
    '1.3.6.1.4.1.311.10.3.12': 'msDocumentSigning',
    '1.3.6.1.4.1.311.20.2.2': 'msSmartcardLogin',
    '2.16.840.1.113730.4.1': 'nsSGC',
    '1.3.6.1.4.1.311.54.1.2': 'msRemoteDesktop',
    '2.23.140.1.31': 'evSSLServer',
    # Code-signing key purposes (Authenticode / kernel-mode / macOS) — combine
    # with the base codeSigning (1.3.6.1.5.5.7.3.3) EKU as "Extra EKUs".
    '1.3.6.1.4.1.311.2.1.21': 'msIndividualCodeSigning',
    '1.3.6.1.4.1.311.2.1.22': 'msCommercialCodeSigning',
    '1.3.6.1.4.1.311.10.3.13': 'msLifetimeSigning',
    '1.3.6.1.4.1.311.61.1.1': 'msKernelModeCodeSigning',
    '1.2.840.113635.100.4.1': 'appleCodeSigning',
    '1.2.840.113635.100.4.13': 'appleDeveloperIDApplication',
}


def load_certificate(pem_data):
    """An X.509 certificate from PEM or base64-encoded PEM data, or the one passed in."""
    if isinstance(pem_data, x509.Certificate):
        return pem_data
    if not pem_data:
        return None
    try:
        if isinstance(pem_data, str):
            pem_data = pem_data.encode('utf-8')
        if not pem_data.startswith(b'-----BEGIN'):
            pem_data = base64.b64decode(pem_data)
        return x509.load_pem_x509_certificate(pem_data, default_backend())
    except Exception:
        return None


def _typed_general_name(name):
    """`{type, value}` of a GeneralName; dns, ip and email are the types a CA's creation accepts."""
    if isinstance(name, x509.DNSName):
        return {'type': 'dns', 'value': name.value}
    if isinstance(name, x509.IPAddress):
        return {'type': 'ip', 'value': str(name.value)}
    if isinstance(name, x509.RFC822Name):
        return {'type': 'email', 'value': name.value}
    if isinstance(name, x509.UniformResourceIdentifier):
        return {'type': 'uri', 'value': name.value}
    if isinstance(name, x509.DirectoryName):
        return {'type': 'dirName', 'value': name.value.rfc4514_string()}
    if isinstance(name, x509.RegisteredID):
        return {'type': 'registeredID', 'value': name.value.dotted_string}
    if isinstance(name, x509.OtherName):
        return {'type': 'otherName', 'value': name.type_id.dotted_string}
    return {'type': 'other', 'value': str(getattr(name, 'value', name))}


def parse_certificate_extensions(pem_data):
    """Parse X.509 extensions from PEM, base64-encoded PEM or a loaded certificate."""
    cert = load_certificate(pem_data)
    if not cert:
        return {}

    extensions = {}

    def _get_ext(oid):
        try:
            return cert.extensions.get_extension_for_oid(oid)
        except x509.ExtensionNotFound:
            return None

    # Basic Constraints
    ext = _get_ext(ExtensionOID.BASIC_CONSTRAINTS)
    if ext:
        bc = ext.value
        extensions['basic_constraints'] = {
            'ca': bc.ca,
            'path_length': bc.path_length,
            'critical': ext.critical
        }

    # Key Usage
    ext = _get_ext(ExtensionOID.KEY_USAGE)
    if ext:
        ku = ext.value
        usages = []
        for attr, label in [
            ('digital_signature', 'digitalSignature'),
            ('key_encipherment', 'keyEncipherment'),
            ('content_commitment', 'nonRepudiation'),
            ('data_encipherment', 'dataEncipherment'),
            ('key_agreement', 'keyAgreement'),
            ('key_cert_sign', 'keyCertSign'),
            ('crl_sign', 'cRLSign'),
        ]:
            try:
                if getattr(ku, attr):
                    usages.append(label)
            except ValueError:
                pass
        try:
            if ku.key_agreement:
                if ku.encipher_only:
                    usages.append('encipherOnly')
                if ku.decipher_only:
                    usages.append('decipherOnly')
        except ValueError:
            pass
        extensions['key_usage'] = {'usages': usages, 'critical': ext.critical}

    # Extended Key Usage
    ext = _get_ext(ExtensionOID.EXTENDED_KEY_USAGE)
    if ext:
        eku_list = []
        for oid in ext.value:
            name = EKU_NAMES.get(oid.dotted_string, oid._name)
            if name == 'Unknown OID':
                name = oid.dotted_string
            eku_list.append({'name': name, 'oid': oid.dotted_string})
        extensions['extended_key_usage'] = {'usages': eku_list, 'critical': ext.critical}

    # Subject Alternative Names
    ext = _get_ext(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
    if ext:
        san_entries = _parse_san(ext.value)
        extensions['subject_alt_names'] = {'entries': san_entries, 'critical': ext.critical}

    # Subject Key Identifier
    ext = _get_ext(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
    if ext:
        extensions['subject_key_identifier'] = {
            'value': ext.value.key_identifier.hex(':').upper(),
            'critical': ext.critical
        }

    # Authority Key Identifier
    ext = _get_ext(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
    if ext:
        extensions['authority_key_identifier'] = {'critical': ext.critical, **aki_fields(ext.value)}

    # CRL Distribution Points
    ext = _get_ext(ExtensionOID.CRL_DISTRIBUTION_POINTS)
    if ext:
        cdps = []
        for dp in ext.value:
            if dp.full_name:
                for name in dp.full_name:
                    cdps.append(str(name.value) if hasattr(name, 'value') else str(name))
        extensions['crl_distribution_points'] = {'urls': cdps, 'critical': ext.critical}

    # Authority Information Access
    ext = _get_ext(ExtensionOID.AUTHORITY_INFORMATION_ACCESS)
    if ext:
        ocsp_urls = []
        ca_issuers = []
        for desc in ext.value:
            if desc.access_method == x509.oid.AuthorityInformationAccessOID.OCSP:
                ocsp_urls.append(str(desc.access_location.value))
            elif desc.access_method == x509.oid.AuthorityInformationAccessOID.CA_ISSUERS:
                ca_issuers.append(str(desc.access_location.value))
        extensions['authority_info_access'] = {
            'ocsp': ocsp_urls,
            'ca_issuers': ca_issuers,
            'critical': ext.critical
        }

    # Certificate Policies
    ext = _get_ext(ExtensionOID.CERTIFICATE_POLICIES)
    if ext:
        policies = []
        for policy in ext.value:
            policy_data = {'oid': policy.policy_identifier.dotted_string}
            if policy.policy_identifier._name != 'Unknown OID':
                policy_data['name'] = policy.policy_identifier._name
            elif policy_data['oid'] in RESERVED_POLICY_NAMES:
                policy_data['name'] = RESERVED_POLICY_NAMES[policy_data['oid']]
            if policy.policy_qualifiers:
                qualifiers = []
                for q in policy.policy_qualifiers:
                    if isinstance(q, str):
                        qualifiers.append({'type': 'CPS', 'value': q})
                    elif hasattr(q, 'notice_reference') or hasattr(q, 'explicit_text'):
                        if hasattr(q, 'explicit_text') and q.explicit_text:
                            qualifiers.append({'type': 'UserNotice', 'value': q.explicit_text})
                policy_data['qualifiers'] = qualifiers
            policies.append(policy_data)
        extensions['certificate_policies'] = {'policies': policies, 'critical': ext.critical}

    # Qualified certificate statements (RFC 3739, ETSI EN 319 412-5)
    ext = _get_ext(QC_STATEMENTS_OID)
    if ext:
        qc_data = describe_qc_extension(ext)
        if qc_data is not None:
            extensions['qc_statements'] = qc_data

    # Name Constraints
    ext = _get_ext(ExtensionOID.NAME_CONSTRAINTS)
    if ext:
        nc = ext.value
        nc_data = {'critical': ext.critical}
        if nc.permitted_subtrees:
            nc_data['permitted'] = [str(s.value) if hasattr(s, 'value') else str(s) for s in nc.permitted_subtrees]
        if nc.excluded_subtrees:
            nc_data['excluded'] = [str(s.value) if hasattr(s, 'value') else str(s) for s in nc.excluded_subtrees]
        # The same subtrees typed as a CA's creation takes them ({type, value}): a bare string cannot
        # tell a dNSName from an rfc822Name or a URI
        if nc.permitted_subtrees:
            nc_data['permitted_names'] = [_typed_general_name(s) for s in nc.permitted_subtrees]
        if nc.excluded_subtrees:
            nc_data['excluded_names'] = [_typed_general_name(s) for s in nc.excluded_subtrees]
        extensions['name_constraints'] = nc_data

    # Signed Certificate Timestamps (SCT) — RFC 6962
    SCT_OID = x509.ObjectIdentifier("1.3.6.1.4.1.11129.2.4.2")
    try:
        sct_ext = cert.extensions.get_extension_for_oid(SCT_OID)
        if sct_ext:
            extensions['signed_certificate_timestamps'] = {
                'present': True,
                'critical': sct_ext.critical,
            }
    except x509.ExtensionNotFound:
        pass

    # Everything else, custom extensions included: OID, criticality and raw value
    shown = set(SHOWN_EXTENSION_OIDS) | ({QC_STATEMENTS_OID} if 'qc_statements' in extensions else set())
    other = describe_other_extensions(cert.extensions, shown)
    if other:
        extensions['other_extensions'] = other

    return extensions


def parse_certificate_info(pem_data):
    """Parse key info, signature algorithm, and fingerprints from PEM data.
    Returns dict with key_algorithm, key_size, signature_algorithm, fingerprints."""
    cert = load_certificate(pem_data)
    if not cert:
        return {}

    info = {}

    # Key algorithm and size
    foreign = describe_public_key(cert)
    pub_key = None if foreign else cert.public_key()
    facts = key_facts(cert)
    info['security_level'], info['post_quantum'] = facts['security_level'], facts['post_quantum']
    if facts['post_quantum']:
        info['key_algorithm'], info['key_size'] = facts['key_algorithm'], None
        if foreign:
            info['key_oid'] = foreign['oid']
    elif foreign:
        info['key_algorithm'] = foreign['label']
        info['key_size'] = foreign['key_size']
        info['key_oid'] = foreign['oid']
    elif isinstance(pub_key, rsa.RSAPublicKey):
        info['key_algorithm'] = 'RSA'
        info['key_size'] = pub_key.key_size
    elif isinstance(pub_key, ec.EllipticCurvePublicKey):
        info['key_algorithm'] = 'EC'
        info['key_size'] = pub_key.key_size
        info['curve'] = pub_key.curve.name
    elif isinstance(pub_key, ed25519.Ed25519PublicKey):
        info['key_algorithm'] = 'Ed25519'
        info['key_size'] = 256
    elif isinstance(pub_key, ed448.Ed448PublicKey):
        info['key_algorithm'] = 'Ed448'
        info['key_size'] = 448
    elif isinstance(pub_key, dsa.DSAPublicKey):
        info['key_algorithm'] = 'DSA'
        info['key_size'] = pub_key.key_size
    else:
        info['key_algorithm'] = type(pub_key).__name__

    # Signature algorithm
    info['signature_algorithm'] = signature_algorithm_label(cert)

    # Fingerprints
    der_data = cert.public_bytes(serialization.Encoding.DER)
    info['fingerprint_sha256'] = hashlib.sha256(der_data).hexdigest()
    info['fingerprint_sha1'] = hashlib.sha1(der_data, usedforsecurity=False).hexdigest()

    return info


def aki_fields(aki):
    """The fields an AKI carries (RFC 5280 §4.2.1.1): ``key_id``, ``issuer`` (typed names as the SANs,
    a DirName in RFC 4514) and ``serial`` in hexadecimal, 0 included; an absent field has no key."""
    fields = {}
    if aki.key_identifier:
        fields['key_id'] = aki.key_identifier.hex(':').upper()
    if aki.authority_cert_issuer:
        fields['issuer'] = [
            {'type': 'DirName', 'value': name.value.rfc4514_string()} if isinstance(name, x509.DirectoryName)
            else _parse_san([name])[0] for name in aki.authority_cert_issuer]
    if aki.authority_cert_serial_number is not None:
        fields['serial'] = format(aki.authority_cert_serial_number, 'X')
    return fields


def san_texts(san_value):
    """Each SAN as "TYPE:value" ("DNS:a.example", "IP:192.0.2.1"), the form of Certificate.san_entries,
    which knows DNS, IP, Email, URI and UPN; here also DirName, RegisteredID, OtherName(<oid>) and Unknown."""
    return [f"{e['type']}:{e['value']}" for e in _parse_san(san_value)]


def _parse_san(san_value):
    """Parse SAN extension value into typed entries."""
    entries = []
    for name in san_value:
        if isinstance(name, x509.DNSName):
            entries.append({'type': 'DNS', 'value': name.value})
        elif isinstance(name, x509.IPAddress):
            entries.append({'type': 'IP', 'value': str(name.value)})
        elif isinstance(name, x509.RFC822Name):
            entries.append({'type': 'Email', 'value': name.value})
        elif isinstance(name, x509.UniformResourceIdentifier):
            entries.append({'type': 'URI', 'value': name.value})
        elif isinstance(name, x509.DirectoryName):
            dn_parts = [f"{attr.oid._name}={attr.value}" for attr in name.value]
            entries.append({'type': 'DirName', 'value': ', '.join(dn_parts)})
        elif isinstance(name, x509.OtherName):
            oid_str = name.type_id.dotted_string
            try:
                from asn1crypto.core import UTF8String
                upn_value = UTF8String.load(name.value).native
                if oid_str == '1.3.6.1.4.1.311.20.2.3':
                    entries.append({'type': 'UPN', 'value': upn_value})
                else:
                    entries.append({'type': f'OtherName({oid_str})', 'value': upn_value})
            except Exception:
                entries.append({'type': f'OtherName({oid_str})', 'value': name.value.hex()})
        elif isinstance(name, x509.RegisteredID):
            entries.append({'type': 'RegisteredID', 'value': name.value.dotted_string})
        else:
            entries.append({'type': 'Unknown', 'value': str(name)})
    return entries
