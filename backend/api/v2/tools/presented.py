"""What a TLS server presented, as the SSL Checker answers it and discovery shows a certificate found."""
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import ExtensionOID

from . import cert_to_dict, get_extension_value
from .chain import chain_entry, issuance_order


def presented_chain(leaf, presented_ders):
    """The certificates the server sent, the leaf first, then each one that names the previous
    one's issuer as subject (RFC 8446 §4.4.2 order, the server's own order not trusted), then
    the rest in the order sent, on_path telling them apart (whole Names compared, never the lossy
    dict of format_name)."""
    leaf_der = leaf.public_bytes(Encoding.DER)
    others, seen = [], {leaf_der}
    for index, der in enumerate(presented_ders or ()):
        if der in seen:
            continue
        seen.add(der)
        try:
            others.append((index, x509.load_der_x509_certificate(der)))
        except ValueError:
            continue
    path, rest = issuance_order((0, leaf), others)
    return ([chain_entry(cert, index, True) for index, cert in path]
            + [chain_entry(cert, index, False) for index, cert in rest])


def _names_host(cert, hostname):
    for name in get_extension_value(cert, ExtensionOID.SUBJECT_ALTERNATIVE_NAME) or ():
        if isinstance(name, x509.DNSName):
            if name.value == hostname:
                return True
            if name.value.startswith('*.'):
                domain = name.value[2:]
                if hostname.endswith(domain) and hostname.count('.') == domain.count('.') + 1:
                    return True
    return False


def presentation(cert, presented_ders, hostname, port, protocol, tls_version, cipher, name_known=True):
    """The certificate, the handshake that presented it and what is wrong with it. *name_known* is
    False when *hostname* is an address nobody said the clients use: its absence from the names is no issue."""
    from .decoder import _completes_pending_request
    info = cert_to_dict(cert)
    info.update(hostname=hostname, port=port, protocol=protocol, cipher=cipher, tls_version=tls_version,
                pem=cert.public_bytes(Encoding.PEM).decode('ascii'), chain=presented_chain(cert, presented_ders))
    # The leaf the page offers to import is announced as the decoder announces it
    info['chain'][0]['completes_pending_request'] = _completes_pending_request(cert)
    info['hostname_match'] = _names_host(cert, hostname) if name_known else None
    info['self_signed'] = cert.subject == cert.issuer

    issues = []
    if info['status'] == 'expired':
        issues.append('Certificate has expired')
    elif info['status'] == 'not_yet_valid':
        issues.append('Certificate is not yet valid')
    if info['hostname_match'] is False:
        issues.append(f'Hostname mismatch: {hostname} not in SANs')
    if info['self_signed']:
        issues.append('Self-signed certificate')
    left = info['days_until_expiry']  # None: without expiry (#497)
    if left is not None and left < 30 and info['status'] == 'valid':
        issues.append(f'Expires in {left} days')
    info.update(issues=issues, has_issues=bool(issues))
    return info
