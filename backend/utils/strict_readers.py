"""What strict X.509 readers (Go, newer cryptography releases) refuse in a stored
certificate, read on the DER so that a certificate they cannot load is still described."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import asn1crypto.core
import asn1crypto.parser
import asn1crypto.x509

# Attributes typed IA5String whatever tag they carry (RFC 2985 §5.2.1, RFC 4519 §2.4)
_IA5_ATTRIBUTES = {'1.2.840.113549.1.9.1': 'emailAddress', '0.9.2342.19200300.100.1.25': 'domainComponent'}
_ATTRIBUTE_NAMES = {**_IA5_ATTRIBUTES, '2.5.4.5': 'serialNumber', '2.5.4.6': 'C'}
_IA5STRING, _PRINTABLESTRING = 22, 19
_PRINTABLE = re.compile(rb"[A-Za-z0-9 '()+,\-./:=?]*")
_SAN_OID = '2.5.29.17'
# GeneralName [1] rfc822Name, [2] dNSName, [6] uniformResourceIdentifier: IA5String
_IA5_GENERAL_NAMES = {1: 'e-mail address', 2: 'DNS name', 6: 'URI'}


@dataclass
class Defects:
    subject: list = field(default_factory=list)   # (attribute name, string type)
    issuer: list = field(default_factory=list)
    empty_san: bool = False
    san: list = field(default_factory=list)       # (kind, value) of non-ASCII entries
    empty_subject: bool = False                   # not a defect: tells whether the SAN may go

    def __bool__(self):
        return bool(self.subject or self.issuer or self.empty_san or self.san)


def _tlvs(contents: bytes):
    """The TLVs a constructed value holds: (class, tag, contents)."""
    pointer = 0
    while pointer < len(contents):
        class_, _method, tag, header, inner, trailer = asn1crypto.parser.parse(contents[pointer:])
        yield class_, tag, inner, contents[pointer:pointer + len(header) + len(inner) + len(trailer)]
        pointer += len(header) + len(inner) + len(trailer)


def name_defects(name_der: bytes) -> list:
    """Attributes of a Name whose value its string type cannot hold."""
    found = []
    _c, _m, _t, _h, rdn_sequence, _tr = asn1crypto.parser.parse(name_der)
    for _class, _tag, rdn, _raw in _tlvs(rdn_sequence):
        for _class, _tag, attribute, _raw in _tlvs(rdn):
            (_, _, _, oid_der), (value_class, value_tag, value, _) = list(_tlvs(attribute))[:2]
            oid = asn1crypto.core.ObjectIdentifier.load(oid_der).dotted
            label = _ATTRIBUTE_NAMES.get(oid, oid)
            if oid in _IA5_ATTRIBUTES or (value_class == 0 and value_tag == _IA5STRING):
                bad = None if value.isascii() else 'IA5String'
            elif value_class == 0 and value_tag == _PRINTABLESTRING:
                bad = None if _PRINTABLE.fullmatch(value) else 'PrintableString'
            else:
                bad = None
            if bad and (label, bad) not in found:
                found.append((label, bad))
    return found


def certificate_defects(der: bytes) -> Defects | None:
    """The defects of a DER certificate; None when it cannot be parsed at all."""
    try:
        tbs = asn1crypto.x509.Certificate.load(der)['tbs_certificate']
        subject = tbs['subject'].dump()
        defects = Defects(subject=name_defects(subject), issuer=name_defects(tbs['issuer'].dump()),
                          empty_subject=subject == b'\x30\x00')
        for extension in tbs['extensions'] or ():
            if extension['extn_id'].dotted != _SAN_OID:
                continue
            raw = extension['extn_value'].contents
            if raw == b'\x30\x00':
                defects.empty_san = True
                continue
            _c, _m, _t, _h, names, _tr = asn1crypto.parser.parse(raw)
            for class_, tag, value, _raw in _tlvs(names):
                if class_ == 2 and tag in _IA5_GENERAL_NAMES and not value.isascii():
                    defects.san.append((_IA5_GENERAL_NAMES[tag], value.decode('utf-8', 'replace')))
        return defects
    except (ValueError, TypeError, KeyError):
        return None
