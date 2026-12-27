"""What a request may put in a certificate's subject and SAN on the CSR paths
(Sign CSR, EST, SCEP, ACME, WSTEP); the issue form derives its names from the
CN with utils.san_parse.auto_san_buckets_from_cn and shares the syntax checks."""
from __future__ import annotations

import re

from cryptography import x509
from cryptography.x509.name import _ASN1Type
from cryptography.x509.oid import NameOID


class RequestRejected(ValueError):
    """A request the CA refuses for its content; its message is safe to show."""


# RFC 5280 annex A upper bounds, in characters
_SUBJECT_BOUNDS = {
    NameOID.COMMON_NAME: ('CN', 64),
    NameOID.ORGANIZATION_NAME: ('O', 64),
    NameOID.ORGANIZATIONAL_UNIT_NAME: ('OU', 64),
    NameOID.LOCALITY_NAME: ('L', 128),
    NameOID.STATE_OR_PROVINCE_NAME: ('ST', 128),
    NameOID.SERIAL_NUMBER: ('serialNumber', 64),
    NameOID.TITLE: ('title', 64),
    NameOID.PSEUDONYM: ('pseudonym', 128),
    NameOID.EMAIL_ADDRESS: ('emailAddress', 255),
}
_COUNTRY_RE = re.compile(r'[A-Za-z]{2}')
# Trunk types whose CN names a host: the only ones a one-label CN becomes a DNS name for
HOST_CERT_TYPES = frozenset({'server_cert', 'server', 'host', 'device_cert',
                             'combined_cert', 'combined_server_client'})
# A CN made of hostname characters only: meant as a host, so worth a word when it gives none
_HOST_TOKEN_RE = re.compile(r'(\*\.)?[A-Za-z0-9_-]{1,63}(\.[A-Za-z0-9_-]{1,63})*\.?')


def subject_bounds_error(subject: x509.Name) -> str | None:
    """First attribute outside RFC 5280 annex A (C: two letters, RFC 4519 §2.2)."""
    for attr in subject:
        value = attr.value if isinstance(attr.value, str) else ''
        if attr.oid == NameOID.COUNTRY_NAME:
            if not _COUNTRY_RE.fullmatch(value):
                return f'C must be a two-letter country code (ISO 3166), got {value!r}'
            if attr._type != _ASN1Type.PrintableString:
                return 'C must be encoded as a PrintableString (RFC 5280 annex A)'
            continue
        bound = _SUBJECT_BOUNDS.get(attr.oid)
        if bound and len(value) > bound[1]:
            return f'{bound[0]} must be {bound[1]} characters or less'
    return None


# X.680 PrintableString alphabet
_PRINTABLE_RE = re.compile(r"[A-Za-z0-9 '()+,\-./:=?]*")
_A_LABEL_HINT = 'write the domain in its A-label form (xn--)'


def ia5_email_error(value: str, where: str = 'subject e-mail address') -> str | None:
    """Refusal of a non-ASCII address in an IA5String (emailAddress, rfc822Name);
    the A-label hint when the local part alone would fit."""
    if not isinstance(value, str) or value.isascii():
        return None
    message = (f'The {where} must be ASCII (IA5String); '
               'internationalized addresses (RFC 9598) are not supported')
    local, at, _domain = value.rpartition('@')
    return f'{message}; {_A_LABEL_HINT}' if at and local.isascii() else message


def subject_encoding_error(subject: x509.Name, kept: bool = False) -> str | None:
    """First attribute its ASN.1 string type cannot hold: emailAddress and domainComponent
    are IA5String (RFC 2985 §5.2.1, RFC 4519 §2.4), serialNumber and any PrintableString
    take the PrintableString alphabet (RFC 5280 annex A); strict readers refuse the rest.
    ``kept``: the subject of the certificate renewed, whose serialNumber keeps its own type."""
    for attr in subject:
        value = attr.value if isinstance(attr.value, str) else ''
        if attr.oid == NameOID.EMAIL_ADDRESS:
            err = ia5_email_error(value)
            if err:
                return err
        elif attr.oid == NameOID.DOMAIN_COMPONENT or attr._type == _ASN1Type.IA5String:
            if not value.isascii():
                label = 'domainComponent' if attr.oid == NameOID.DOMAIN_COMPONENT else attr.oid._name
                return (f'The subject {label} must be ASCII (IA5String); internationalized '
                        'domain names are not supported; write the label in its A-label form (xn--)')
        elif (attr.oid == NameOID.SERIAL_NUMBER and not kept) or attr._type == _ASN1Type.PrintableString:
            if not _PRINTABLE_RE.fullmatch(value):
                return (f'The subject {attr.oid._name} must use the PrintableString alphabet '
                        "(letters, digits, space and ' ( ) + , - . / : = ?)")
    return None


def refuse_copied_subject(subject: x509.Name, what: str) -> None:
    """Refuse a subject copied from a stored certificate (*what* names it) that strict readers
    would refuse; a value kept in its own readable type stays, as on renewal."""
    err = subject_encoding_error(subject, kept=True)
    if err:
        raise RequestRejected(f'{what} cannot be copied: {err}')


def san_encoding_error(names) -> str | None:
    """First dNSName, rfc822Name or URI that is not ASCII: each is an IA5String (RFC 5280 §4.2.1.6)."""
    for name in names or ():
        value = name.value if isinstance(name.value, str) else ''
        if value.isascii():
            continue
        if isinstance(name, x509.RFC822Name):
            return ia5_email_error(value, f'subjectAltName e-mail address {value!r}')
        if isinstance(name, x509.UniformResourceIdentifier):
            return (f'The subjectAltName URI {value!r} must be ASCII (IA5String); '
                    'percent-encode its path and write its host in A-label form (xn--)')
        if isinstance(name, x509.DNSName):
            return (f'The subjectAltName DNS name {value!r} must be ASCII (IA5String); '
                    'write it in its A-label form (xn--)')
    return None


def subject_email_names(subject: x509.Name) -> list:
    """rfc822Names of the subject's emailAddress values (RFC 5280 §4.1.2.6); an
    address off the ASCII mailbox syntax is left out (RFC 8398 is not rfc822Name)."""
    from utils.san_parse import is_valid_san_email
    names = []
    for attr in subject.get_attributes_for_oid(NameOID.EMAIL_ADDRESS):
        value = attr.value.strip() if isinstance(attr.value, str) else ''
        if is_valid_san_email(value) and x509.RFC822Name(value) not in names:
            names.append(x509.RFC822Name(value))
    return names


def _common_name(subject: x509.Name) -> str:
    cns = subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return (cns[0].value or '').strip() if cns else ''


def _cn_dns_name(cn: str) -> str | None:
    """The dNSName a host CN stands for: any name of the RFC 5280 syntax, one
    label included, and a dotted name with an underscore, so that it is refused."""
    from utils.san_parse import dns_name_syntax_error, underscore_host_name
    name = cn[:-1] if cn.endswith('.') else cn
    if name and dns_name_syntax_error(name) is None:
        return name
    return underscore_host_name(cn)


# An S/MIME CN names a person (john.doe), never a host
PERSON_CERT_TYPES = frozenset({'email_cert', 'email'})
# serverAuth, anyExtendedKeyUsage: the certificate can authenticate the host its CN names
_HOST_EKU_OIDS = frozenset({'1.3.6.1.5.5.7.3.1', '2.5.29.37.0'})


def cn_may_name_host(cert_type: str, eku_oids) -> bool:
    """Whether name constraints check a dotted CN as a DNS name: always, except on an
    S/MIME certificate whose EKUs (none means any) cannot authenticate a server."""
    if cert_type not in PERSON_CERT_TYPES or not eku_oids:
        return True
    return any(getattr(oid, 'dotted_string', oid) in _HOST_EKU_OIDS for oid in eku_oids)


_CLIENT_AUTH, _CODE_SIGNING = '1.3.6.1.5.5.7.3.2', '1.3.6.1.5.5.7.3.3'
_SMARTCARD_LOGON = '1.3.6.1.4.1.311.20.2.2'
_PERSON_EKU_OIDS = frozenset({'1.3.6.1.5.5.7.3.4', '1.3.6.1.4.1.311.10.3.4'})  # emailProtection, EFS


def cert_type_for_ekus(eku_oids) -> str:
    """The trunk type of a leaf whose EKUs come from a template or the request
    (SCEP, WSTEP): one able to authenticate a server, or with no EKU, is a server one."""
    dotted = {getattr(oid, 'dotted_string', oid) for oid in eku_oids or ()}
    if not dotted or dotted & _HOST_EKU_OIDS:
        return 'server_cert'
    if dotted & _PERSON_EKU_OIDS:
        return 'email_cert'
    if _CLIENT_AUTH in dotted or (_SMARTCARD_LOGON in dotted
                                  and dotted <= {_CLIENT_AUTH, _SMARTCARD_LOGON}):
        return 'client_cert'
    return 'code_signing' if dotted == {_CODE_SIGNING} else 'server_cert'


def visible_host_text(name) -> str:
    """*name* as a reader takes it for a host: its hidden characters, the space around it and its root
    dots removed, the full-width and ideographic forms made plain (UTS #46), the case lowered."""
    import unicodedata
    text = name if isinstance(name, str) else ''
    if not (text.isascii() and text.isprintable()):
        from services.approval_names import HIDDEN
        text = unicodedata.normalize('NFKC', text).replace('\u3002', '.')
        text = ''.join(c for c in text if c.isspace() or (c.isprintable() and not HIDDEN.match(c)))
    return text.strip().rstrip('.').lower()


def a_labels(name: str) -> str:
    """*name* with each label outside ASCII in its A-label form (RFC 5890 §2.3.2.1); as written when it has none."""
    import idna

    def plain(label):
        try:
            return label if label.isascii() else idna.encode(label, uts46=True).decode('ascii')
        except (idna.IDNAError, UnicodeError):
            return label
    return name if name.isascii() else '.'.join(map(plain, name.split('.')))


def cn_may_be_host(cn) -> bool:
    """Whether *cn* is a host name or a wildcard, by the very rules that copy a CN to a DNS name, however
    it is written: a letter outside ASCII (an IDN) and a wildcard count as a letter there."""
    from utils.san_parse import cn_looks_like_hostname
    text = ''.join('x' if c == '*' or (not c.isascii() and c.isalnum()) else c for c in visible_host_text(cn))
    return any(cn_looks_like_hostname(v) or _cn_dns_name(v.strip()) is not None for v in (cn, text) if isinstance(v, str))


def _non_host_cn_dns_name(cn: str, cert_type: str) -> str | None:
    """A client or code-signing CN names a host only when dotted and valid, as a
    machine's client certificate does (#389); an S/MIME CN never does."""
    from utils.san_parse import dns_name_syntax_error
    if cert_type in PERSON_CERT_TYPES:
        return None
    name = cn[:-1] if cn.endswith('.') else cn
    return name if '.' in name and dns_name_syntax_error(name) is None else None


def cn_implied_names(subject: x509.Name, cert_type: str) -> list:
    """SAN entries a subject implies: an IP or address CN, a DNS name CN (one
    label for a host type only, none for S/MIME) and every valid emailAddress;
    none for a CA."""
    from ipaddress import ip_address

    from utils.san_parse import cn_looks_like_email, cn_looks_like_ip
    if cert_type == 'intermediate_ca':
        return []
    names = []
    cn = _common_name(subject)
    dns = (_cn_dns_name(cn) if cert_type in HOST_CERT_TYPES
           else _non_host_cn_dns_name(cn, cert_type))
    if cn_looks_like_ip(cn):
        names.append(x509.IPAddress(ip_address(cn)))
    elif cn_looks_like_email(cn):
        names.append(x509.RFC822Name(cn))
    elif dns:
        names.append(x509.DNSName(dns))
    names += [n for n in subject_email_names(subject) if n not in names]
    return names


def cn_without_name_notice(subject: x509.Name, cert_type: str) -> str | None:
    """Notice for a host certificate's CN shaped like a host name that gives no SAN entry."""
    from utils.san_parse import cn_looks_like_ip
    cn = _common_name(subject)
    if (cert_type not in HOST_CERT_TYPES or not _HOST_TOKEN_RE.fullmatch(cn)
            or cn_looks_like_ip(cn) or _cn_dns_name(cn)):
        return None
    return (f'CN {cn!r} is not a DNS name (RFC 5280 §4.2.1.6): '
            'the certificate carries no DNS name for it')


def malformed_dns_names(names) -> list:
    """dNSName values outside the RFC 5280 §4.2.1.6 preferred name syntax."""
    from utils.san_parse import dns_name_syntax_error
    return [n.value for n in names or ()
            if isinstance(n, x509.DNSName) and dns_name_syntax_error(n.value)]


def refuse_malformed_request(subject, names, renewal_of=None, *, caller_subject=False) -> None:
    """Refuse a subject past RFC 5280 annex A (``subject`` None: not checked) or
    a dNSName off the preferred syntax; what a renewed certificate holds stays.
    ``caller_subject``: built by the caller (WSTEP), its bounds are not re-checked."""
    # A content deviation in a readable encoding is kept on renewal; a violation of
    # the ASN.1 type (SIZE 1..MAX, IA5 or Printable alphabet) is never reproduced.
    if subject is not None:
        # A serialNumber the renewed certificate holds in a readable type (UTF8String) stays
        err = subject_encoding_error(subject, kept=renewal_of is not None and renewal_of.subject == subject)
        if err:
            raise RequestRejected(err)
    if (subject is not None and not caller_subject
            and not (renewal_of is not None and renewal_of.subject == subject)):
        err = subject_bounds_error(subject)
        if err:
            raise RequestRejected(f'CSR subject rejected: {err}')
    err = san_encoding_error(names)
    if err:
        raise RequestRejected(err)
    prior = set()
    if renewal_of is not None:
        try:
            prior = set(renewal_of.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName))
        except x509.ExtensionNotFound:
            pass
    malformed = [v for v in malformed_dns_names(names) if v not in prior]
    if malformed:
        raise RequestRejected(
            'Invalid DNS name(s) in the request: ' + ', '.join(repr(v) for v in malformed))
