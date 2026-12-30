"""What the certificate an EST client presents over TLS lets it obtain; a SCEP or WSTEP renewal
and a re-enrollment follow the same rule on usages (``carried_ekus``) and compare names alike (``san_keys``).

RFC 7030 §3.7 leaves that policy to the server. Under ``own`` (the default) a request holds no name
the presented certificate does not carry, and its certificate no extended key usage that one lacks.
"""
from typing import NamedTuple, Optional

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from utils.cert_extensions import EKU_NAMES, san_texts
from utils.csr_extensions import csr_extensions, extensions_of
from utils.dn_match import prepared_name
from utils.dn_parse import common_names
from utils.request_names import (
    RequestRejected, cn_implied_names, refuse_malformed_request, subject_email_names,
)

CERTIFICATE_NAMES_KEY = 'est_certificate_names'
OWN, ANY = 'own', 'any'
CERT_TYPE = 'device_cert'
_TOLD = 10  # refused names written in one message


class NotCarried(RequestRejected):
    """A name or a usage asked for that the presented certificate does not carry; safe to show."""


class Grant(NamedTuple):
    """What the signature takes from the presented certificate; None: what the request asks for."""
    san: Optional[list] = None
    ekus: Optional[list] = None


def certificate_names_policy() -> str:
    """``own`` or ``any``; anything unreadable is the strict one."""
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=CERTIFICATE_NAMES_KEY).first()
    return ANY if row is not None and row.value == ANY else OWN


def _ascii_lower(text: str) -> str:
    return text.lower() if text.isascii() else text


def name_key(name: x509.GeneralName):
    """The form two equal general names share (RFC 5280 §7.2 to §7.5); None for a type UCM cannot compare."""
    if isinstance(name, x509.DNSName):
        return 'DNS', _ascii_lower(name.value)
    if isinstance(name, x509.IPAddress):
        return 'IP', name.value
    if isinstance(name, x509.RFC822Name):
        local, at, host = name.value.rpartition('@')
        return 'Email', local + at + _ascii_lower(host)
    if isinstance(name, x509.UniformResourceIdentifier):
        scheme, sep, rest = name.value.partition('://')
        if not sep:
            scheme, sep, rest = name.value.partition(':')
            return 'URI', _ascii_lower(scheme) + sep + rest
        end = min((i for i in map(rest.find, '/?#') if i >= 0), default=len(rest))
        user, at, host = rest[:end].rpartition('@')
        return 'URI', _ascii_lower(scheme) + sep + user + at + _ascii_lower(host) + rest[end:]
    if isinstance(name, x509.DirectoryName):
        return 'DirName', prepared_name(name.value)
    if isinstance(name, x509.RegisteredID):
        return 'RegisteredID', name.value.dotted_string
    if isinstance(name, x509.OtherName):
        return 'OtherName', name.type_id.dotted_string, name.value
    return None


def san_keys(names) -> set:
    """The keys of *names*; a type that has none stands as itself, equal to no other."""
    return {name_key(n) or ('Unknown', id(n)) for n in names}


def _value(extensions, cls, default):
    try:
        return extensions.get_extension_for_class(cls).value
    except x509.ExtensionNotFound:
        return default


def _alone(attribute) -> x509.Name:
    return x509.Name([attribute])


def _holder(subject: x509.Name):
    """The CN a certificate of *subject* bears (``most_specific_common_name``), as its attribute."""
    return next((a for rdn in reversed(subject.rdns) for a in rdn if a.oid == NameOID.COMMON_NAME), None)


class _Carried:
    """The names and usages of a certificate, as a request may ask for them again."""

    def __init__(self, cert: x509.Certificate):
        self.ekus = _value(cert.extensions, x509.ExtendedKeyUsage, None)
        self.attributes = {pair for rdn in prepared_name(cert.subject) for pair in rdn}
        self.sans = san_keys(_value(cert.extensions, x509.SubjectAlternativeName, ()))
        self.holder = _holder(cert.subject)
        # A CN names a host, an address or a mailbox only without such a name in the SAN (RFC 2818 §3.1)
        if self.holder is not None:
            kinds = {key[0] for key in self.sans}
            self.sans |= {k for k in map(name_key, cn_implied_names(_alone(self.holder), 'client_cert'))
                          if k[0] not in kinds}
        self.sans |= {name_key(n) for n in subject_email_names(cert.subject)}

    def san(self, name) -> bool:
        return name_key(name) in self.sans

    def _of_san(self, attribute) -> bool:
        """Whether *attribute* (a CN, an e-mail address) stands for a name of the SAN."""
        return any(self.san(n) for n in cn_implied_names(_alone(attribute), CERT_TYPE))

    def attribute(self, attribute) -> bool:
        return prepared_name(_alone(attribute))[0][0] in self.attributes or self._of_san(attribute)

    def is_holder(self, cn) -> bool:
        """Whether the certificate may bear the CN *cn*: its own or a name of its SAN, never a
        container of a directory subject."""
        return (self.holder is not None and prepared_name(_alone(cn)) == prepared_name(_alone(self.holder))
                or self._of_san(cn))


def _refused_names(subject: x509.Name, sans, carried: _Carried) -> list:
    """Each requested name *carried* lacks, as ``TYPE:value`` or ``type=value``."""
    holder = _holder(subject)
    refused = [a.rfc4514_string() for a in subject if not carried.attribute(a)]
    if holder is not None and not carried.is_holder(holder):
        refused.append(holder.rfc4514_string())
    refused += san_texts([n for n in sans if not carried.san(n)])
    return list(dict.fromkeys(refused))


def _written(items) -> str:
    from services.approval_names import written
    shown = [written(i)[:200] for i in items[:_TOLD]]
    return ', '.join(shown) + (f' (+{len(items) - _TOLD})' if len(items) > _TOLD else '')


def _usage_name(oid) -> str:
    return EKU_NAMES.get(oid.dotted_string, oid.dotted_string)


def carried_ekus(asked, held, renewal_of=None) -> Optional[list]:
    """The usages a request asking for *asked* (None: naming none) gets from a certificate holding *held*:
    never one it lacks, ``NotCarried`` when none is left. None when *held* restricts nothing."""
    from services.trust_store.csr_operations_mixin import grantable_ekus, request_ekus
    if held is None or ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE in held:
        return None  # RFC 5280 §4.2.1.12: restricted to nothing
    given = request_ekus(asked, CERT_TYPE, renewal_of)
    kept = [oid for oid in given if oid in held]
    if not kept and asked is None:
        kept = grantable_ekus(held, CERT_TYPE)
    if not kept:
        raise NotCarried('The client certificate does not carry the requested key usage: '
                         + _written([_usage_name(oid) for oid in (asked or given)]))
    return kept


def usages_of(cert_or_csr) -> Optional[x509.ExtendedKeyUsage]:
    """The extended key usages it carries, None without the extension."""
    return _value(extensions_of(cert_or_csr), x509.ExtendedKeyUsage, None)


def _granted_ekus(asked, held, renewal_of=None) -> Optional[list]:
    """The usages of the certificate to issue, when what the request would get exceeds *held*."""
    from services.trust_store.csr_operations_mixin import request_ekus
    kept = carried_ekus(asked, held, renewal_of)
    return None if kept is None or len(kept) == len(request_ekus(asked, CERT_TYPE, renewal_of)) else kept


def reenrolled_ekus(csr, cert) -> Optional[list]:
    """The usages of the renewal of *cert* by /simplereenroll, under the same setting as the first enrollment;
    None: what the request asks for. Its names are the caller's to compare."""
    if certificate_names_policy() == ANY:
        return None
    return _granted_ekus(usages_of(csr), usages_of(cert), cert)


def _requested_names(csr, extensions):
    """``(names the certificate would get, whether the request wrote them)``, as ``sign_csr`` builds them."""
    written_sans = _value(extensions, x509.SubjectAlternativeName, None)
    if written_sans is None:
        return cn_implied_names(csr.subject, CERT_TYPE), False
    return list(written_sans) + [n for n in subject_email_names(csr.subject) if n not in written_sans], True


def grant(csr: x509.CertificateSigningRequest, cert: x509.Certificate) -> Grant:
    """What *csr* gets when *cert* alone authenticates it; :class:`NotCarried` names what it lacks."""
    if certificate_names_policy() == ANY:
        return Grant()
    extensions = csr_extensions(csr)
    names, asked_for = _requested_names(csr, extensions)
    refuse_malformed_request(csr.subject, names)
    try:
        carried = _Carried(cert)
    except (ValueError, x509.UnsupportedGeneralNameType, x509.DuplicateExtension) as e:
        raise NotCarried('The names and usages of the client certificate cannot be read') from e
    # Without a SAN the request asks for its subject only: a name UCM would add from it is left out, not refused
    refused = _refused_names(csr.subject, names if asked_for else (), carried)
    if refused:
        raise NotCarried(f'The client certificate does not carry the requested name: {_written(refused)}')
    ekus = _granted_ekus(_value(extensions, x509.ExtendedKeyUsage, None), carried.ekus)
    san = [n for n in names if carried.san(n)]
    return Grant(None if len(san) == len(names) else san, ekus)


def described(cert: x509.Certificate) -> str:
    """The presented certificate, for the journal: subject, serial number and CA."""
    from services.approval_names import written
    from services.mtls_enrollment import issuing_ca_for
    ca = issuing_ca_for(cert)
    issuer = cert.issuer.rfc4514_string() + (f', {ca.descr}' if ca is not None and ca.descr else '')
    return written(f'client certificate {cert.subject.rfc4514_string() or "without subject"} '
                   f'(serial {cert.serial_number:X}, issued by {issuer})')


def audit_name(cert: x509.Certificate) -> str:
    """Who asked, in the journal: never the bare name, which could be an account's."""
    from services.approval_names import written
    return written('mtls:' + (next(iter(common_names(cert.subject)), None) or f'serial {cert.serial_number:X}'))[:255]
