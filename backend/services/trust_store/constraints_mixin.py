"""
Name constraints mixin for TrustStoreService
"""
import ipaddress
from utils.cert_status import holds_certificate
import logging
import re
from cryptography import x509
from cryptography.x509.oid import NameOID, ExtensionOID

from utils.request_names import RequestRejected

from .validation_helpers import _name_value, _name_matches_subtree

logger = logging.getLogger(__name__)


# Hostname-shaped CN: optional wildcard label then dotted DNS labels. A CN
# like "John Doe" or "Fileserver Backup Key" is a display name, not a DNS
# identity — mapping it to DNSName made client certs fail DNS-permitted
# subtrees they were never subject to.
_DNS_LIKE_CN = re.compile(
    r'^(\*\.)?[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?'
    r'(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$'
)


def _validate_against_cert(ca_cert, names_to_check):
    """Validate names against a single CA cert's NameConstraints. Raises ValueError."""
    try:
        nc_ext = ca_cert.extensions.get_extension_for_oid(ExtensionOID.NAME_CONSTRAINTS)
        nc = nc_ext.value
    except x509.ExtensionNotFound:
        return
    except Exception as exc:
        # A NameConstraints extension cryptography cannot parse (legacy or
        # malformed CA) must not brick every issuance from that CA — pre-2.200
        # these paths did not reach the constraint at all.
        logger.warning(
            "Unreadable NameConstraints on CA %s; skipping constraint check: %s",
            getattr(ca_cert, 'subject', '?'), exc,
        )
        return

    permitted = nc.permitted_subtrees or []
    excluded = nc.excluded_subtrees or []
    if not permitted and not excluded:
        return

    excluded_names = []
    outside_permitted_names = []
    for name in names_to_check:
        name_value = _name_value(name)
        if any(_name_matches_subtree(name, subtree) for subtree in excluded):
            if name_value not in excluded_names:
                excluded_names.append(name_value)
            continue

        same_type_permitted = [
            subtree for subtree in permitted
            if type(subtree) is type(name)
            # an otherName subtree only constrains names of its own type-id
            and (not isinstance(name, x509.OtherName) or subtree.type_id == name.type_id)
        ]
        if same_type_permitted and not any(
            _name_matches_subtree(name, subtree) for subtree in same_type_permitted
        ):
            if name_value not in outside_permitted_names:
                outside_permitted_names.append(name_value)

    errors = []
    if excluded_names:
        errors.append(
            "Names excluded by CA NameConstraints: " + ", ".join(excluded_names)
        )
    if outside_permitted_names:
        errors.append(
            "Names outside CA permitted NameConstraints: "
            + ", ".join(outside_permitted_names)
        )
    if errors:
        raise RequestRejected("; ".join(errors))


def ca_certificates_by_subject():
    """``[(subject, certificate)]`` of every CA certificate stored that parses, as
    ``_chain_certs_above`` walks them; what was read so far on an error."""
    candidates = []
    try:
        import base64
        from models import CA
        for ca in CA.query.filter(holds_certificate(CA)).all():
            try:
                pem = base64.b64decode(ca.crt)
                cert = x509.load_pem_x509_certificate(pem)
                candidates.append((cert.subject.public_bytes(), cert))
            except Exception:
                continue
    except Exception:
        return candidates
    return candidates


def _chain_certs_above(ca_cert, candidates=None):
    """Return the issuer CA certs above ca_cert, walking the DB CA table by
    subject/issuer name (*candidates*, when a caller already read it). Best-effort: on any
    error, returns what was collected so far (the direct-CA check still applies). Bounded to avoid cycles."""
    chain = []
    # Read and parsed once, not once per chain level
    candidates = ca_certificates_by_subject() if candidates is None else candidates
    current = ca_cert
    seen = set()
    for _ in range(16):  # depth guard
        issuer_bytes = current.issuer.public_bytes()
        subject_bytes = current.subject.public_bytes()
        if issuer_bytes == subject_bytes:
            break  # self-signed root
        if issuer_bytes in seen:
            break  # cycle guard
        seen.add(issuer_bytes)
        parent = next(
            (cert for subj, cert in candidates if subj == issuer_bytes), None
        )
        if parent is None:
            break
        chain.append(parent)
        current = parent
    return chain


def _cert_name_values(cert):
    """(type-name, value) pairs a certificate already carries: SAN entries
    plus its CN — used to grace renewals at par."""
    values = set()
    try:
        cn_attrs = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        for attr in cn_attrs:
            values.add(('cn', str(attr.value).lower()))
    except Exception:
        pass
    try:
        # Subject DN emailAddress is an rfc822 identity too (RFC 5280
        # §4.2.1.10); key it as RFC822Name so the renewal-at-par check below
        # matches it the same way it matches a SAN rfc822Name.
        for attr in cert.subject.get_attributes_for_oid(NameOID.EMAIL_ADDRESS):
            values.add(('RFC822Name', str(attr.value).lower()))
    except Exception:
        pass
    try:
        # The subject itself, as checked against directoryName subtrees
        if len(cert.subject):
            values.add(('DirectoryName', str(_name_value(x509.DirectoryName(cert.subject))).lower()))
    except Exception:
        pass
    try:
        san = cert.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME
        )
        for name in san.value:
            values.add((type(name).__name__, str(_name_value(name)).lower()))
    except Exception:
        pass
    return values


def validate_name_constraints(ca_cert, subject, san_names=None, renewal_of=None,
                              cn_may_name_host=True):
    """Validate subject and SANs against the NameConstraints of the whole CA
    chain (RFC 5280 §4.2.1.10) — the direct issuer AND every CA above it, so a
    constraint set on a root is enforced even when an intermediate carries none.

    ``renewal_of``: the certificate being renewed, when this issuance is a
    renewal. Names already present in that certificate are exempt (renewal at
    par): certificates legitimately issued before constraint enforcement (or
    before the CA's constraints were tightened) must stay renewable — blocking
    them strands entire fleets at expiry. Violations on carried-over names are
    logged; only names NEW to this request are enforced.

    ``cn_may_name_host``: False for an S/MIME certificate that cannot authenticate a
    server (utils.request_names.cn_may_name_host): its dotted CN (john.doe) names a person.
    """
    names_to_check = []
    try:
        # Every CN (a subject may carry several; only the first used to be
        # checked, so a second CN in an excluded subtree went through)
        for attr in subject.get_attributes_for_oid(NameOID.COMMON_NAME):
            cn_value = attr.value
            if '@' in cn_value:
                names_to_check.append(x509.RFC822Name(cn_value))
            elif cn_may_name_host and _DNS_LIKE_CN.match(cn_value or ''):
                names_to_check.append(x509.DNSName(cn_value))
            # Non-hostname CNs ("John Doe") carry no DNS/email identity —
            # RFC 5280 name constraints do not apply to them.
    except Exception:
        pass
    try:
        # RFC 5280 §4.2.1.10: directoryName subtrees constrain the subject
        if len(subject):
            names_to_check.append(x509.DirectoryName(subject))
    except Exception:
        pass

    try:
        # rfc822Name constraints apply to the subject DN emailAddress attribute,
        # not only to SAN rfc822Names (RFC 5280 §4.2.1.10). Checking it here
        # covers every issuance path (direct, approval, CSR signing, SCEP,
        # renewal, TSA signer) since they all pass the built subject.
        for attr in subject.get_attributes_for_oid(NameOID.EMAIL_ADDRESS):
            if attr.value:
                names_to_check.append(x509.RFC822Name(attr.value))
    except Exception:
        pass

    if san_names:
        names_to_check.extend(san_names)

    if not names_to_check:
        return

    if renewal_of is not None:
        existing = _cert_name_values(renewal_of)
        graced, enforced = [], []
        for name in names_to_check:
            value = str(_name_value(name)).lower()
            if (type(name).__name__, value) in existing or ('cn', value) in existing:
                graced.append(name)
            else:
                enforced.append(name)
        if graced:
            try:
                _validate_against_cert(ca_cert, graced)
                for parent_cert in _chain_certs_above(ca_cert):
                    _validate_against_cert(parent_cert, graced)
            except ValueError as exc:
                logger.warning(
                    "Renewal at par: carried-over names violate current CA "
                    "NameConstraints but are graced (%s)", exc,
                )
        names_to_check = enforced
        if not names_to_check:
            return

    _validate_against_cert(ca_cert, names_to_check)
    for parent_cert in _chain_certs_above(ca_cert):
        _validate_against_cert(parent_cert, names_to_check)


class ConstraintsMixin:
    """Name constraints validation mixin"""

    @staticmethod
    def _build_general_subtrees(constraints):
        """Build GeneralSubtree list from constraint dicts for NameConstraints."""
        if not constraints:
            return None
        subtrees = []
        for c in constraints:
            ctype = c.get('type', '').lower()
            value = c.get('value', '')
            if not value:
                continue
            if ctype == 'dns':
                subtrees.append(x509.DNSName(value))
            elif ctype == 'ip':
                subtrees.append(x509.IPAddress(ipaddress.ip_network(value)))
            elif ctype == 'email':
                subtrees.append(x509.RFC822Name(value))
        return subtrees if subtrees else None

    _validate_name_constraints = staticmethod(validate_name_constraints)
