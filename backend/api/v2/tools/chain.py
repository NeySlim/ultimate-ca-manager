"""Certificate chains as the tools hand them back: the issuance path from a certificate, followed by
name, then whatever else was given, each certificate with its PEM."""
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from . import cert_to_dict

# The fields of a chain entry the SSL checker returns; the decoder keeps the whole cert_to_dict
CHECK_ENTRY_FIELDS = ('subject', 'issuer', 'serial_number', 'not_valid_before', 'not_valid_after',
                      'status', 'days_until_expiry', 'is_ca', 'fingerprints')


def is_ca(cert):
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound:
        return False


def chain_entry(cert, presented_index, on_path, fields=CHECK_ENTRY_FIELDS):
    facts = cert_to_dict(cert)
    entry = facts if fields is None else {key: facts[key] for key in fields}
    entry.update(pem=cert.public_bytes(Encoding.PEM).decode('ascii'),
                 self_signed=cert.subject == cert.issuer, presented_index=presented_index, on_path=on_path)
    return entry


def issuance_order(leaf, others):
    """(path, rest) from leaf=(index, cert) and others=[(index, cert)]: the path is the leaf, then each
    certificate whose whole Name is the previous one's issuer; rest keeps the order given."""
    others = list(others)
    ordered = [leaf]
    current = leaf[1]
    while current.subject != current.issuer:
        named = [item for item in others if item[1].subject == current.issuer]
        # A CA certificate wins over a non-CA given with the issuer's exact name.
        parent = next((item for item in named if is_ca(item[1])), named[0] if named else None)
        if parent is None:
            break
        others.remove(parent)
        ordered.append(parent)
        current = parent[1]
    return ordered, others


def unique_by_der(certs):
    """[(index, cert)] in the order given, a certificate given twice kept at its first position."""
    seen, kept = set(), []
    for index, cert in enumerate(certs):
        der = cert.public_bytes(Encoding.DER)
        if der not in seen:
            seen.add(der)
            kept.append((index, cert))
    return kept


def subject_of(items):
    """The certificate that issues none of the others, named as their issuer; the first given among
    several, the first given when every one issues another (a loop of names)."""
    for item in items:
        if not any(other is not item and other[1].issuer == item[1].subject for other in items):
            return item
    return items[0]
