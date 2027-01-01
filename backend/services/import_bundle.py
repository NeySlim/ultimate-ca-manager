"""One imported file: the certificate it is about, and the CA certificates that came with it."""
import base64
from dataclasses import dataclass, field
from itertools import islice
from typing import NamedTuple

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes

from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
from utils.cert_issuer import (
    authority_key_identifier_hex, cas_by_ski, is_self_signed, issued_by, private_key_matches)
from utils.certificate_readability import UnreadableCertificate, load_certificate, raise_if_not_der
from utils.key_codec import MalformedKey, refuse_eddsa_key
from utils.pem_blocks import is_certificate, is_private_key, pem_blocks
from utils.pkcs12_import import refuse_pkcs12_import
from fips_mode import FipsRestricted

SEVERAL_CERTIFICATES = 'several_certificates'
CAS_NOT_IMPORTED, CERTIFICATES_IGNORED = 'file_cas_not_imported', 'file_certificates_ignored'
BLOCKS_UNREADABLE, KEYS_IGNORED = 'file_blocks_unreadable', 'file_keys_ignored'

# What one certificate and its chain may hold; more belongs to the Smart Import
MAX_CERTIFICATES, MAX_KEYS = 100, 10
MAX_BYTES = 5 * 1024 * 1024  # as the Smart Import
_NAMED = 5


class SeveralCertificates(ValueError):
    """The file holds several certificates and nothing says which one to import; ``details`` for the API."""

    def __init__(self, message, subjects=()):
        super().__init__(message)
        self.details = {'code': SEVERAL_CERTIFICATES, 'subjects': list(subjects)}


class FileContents(NamedTuple):
    """What a file holds, in its order. *named*: the certificate its format designates (a PKCS#12: the key's)."""
    format: str
    certs: list
    named: object = None
    key: object = None
    unreadable: int = 0


@dataclass
class Bundle:
    """The certificate retained, its key, and the others of the file: *chain* those above it."""
    cert: x509.Certificate
    private_key: object
    format: str
    chain: list = field(default_factory=list)
    strays: list = field(default_factory=list)
    unreadable: int = 0
    unused_keys: int = 0


def refuse_too_large(file_data):
    """Before anything reads the file: UnreadableCertificate past MAX_BYTES."""
    if len(file_data) > MAX_BYTES:
        raise UnreadableCertificate(f'The file is too large: at most {MAX_BYTES // (1024 * 1024)} MB')


def _distinct_blocks(file_data, wanted, most, what):
    """The distinct PEM blocks of *file_data* that *wanted* accepts; the reading stops past *most*."""
    found = {}
    for block in pem_blocks(file_data, wanted):
        found[block.text] = None
        if len(found) > most:
            raise SeveralCertificates(f'The file holds more than {most} {what}: use the Smart Import')
    return list(found)


def file_contents(file_data, filename, password=None, first_only=False):
    """The certificates of a PEM, DER, PKCS#7 or PKCS#12. An unreadable first PEM block is an error, a
    later one is counted. *first_only*: a PEM is not read past its first certificate."""
    from cryptography.hazmat.primitives.serialization import pkcs7
    from services.import_service import KeyPasswordError
    from services.smart_import.parser import PasswordNotTried, open_pkcs12
    from utils.key_cost import RequestTooCostly
    if b'-----BEGIN' in file_data:
        certs = []
        if b'-----BEGIN PKCS7-----' in file_data:
            try:
                certs = pkcs7.load_pem_pkcs7_certificates(file_data)
            except Exception:  # noqa: BLE001  # a CERTIFICATE block may follow
                certs = []
        unreadable = 0
        if not certs:
            blocks = ([b.text for b in islice(pem_blocks(file_data, is_certificate), 1)] if first_only else
                      _distinct_blocks(file_data, is_certificate, MAX_CERTIFICATES, 'certificates'))
            first, *others = blocks or [file_data]
            certs = [load_certificate(first)]
            for block in others:
                try:
                    certs.append(load_certificate(block))
                except Exception:  # noqa: BLE001  # told, the certificate itself was read
                    unreadable += 1
        return FileContents('pem', certs, unreadable=unreadable)
    if filename.endswith(('.p12', '.pfx')):
        refuse_pkcs12_import()
        try:
            key, cert, more = open_pkcs12(file_data, password.encode() if password else None)
        except (PasswordNotTried, RequestTooCostly) as e:
            raise KeyPasswordError(str(e)) from e
        except UnsupportedForKeyAlgorithm:
            raise
        except Exception as e:
            if 'password' in str(e).lower() or 'mac' in str(e).lower():
                raise KeyPasswordError('Invalid password for PKCS12 file')
            raise
        return FileContents('pkcs12', [c for c in (cert, *more) if c is not None], cert, key)
    if filename.endswith(('.p7b', '.p7c')):
        try:
            certs = pkcs7.load_der_pkcs7_certificates(file_data)
        except Exception:  # noqa: BLE001
            certs = pkcs7.load_pem_pkcs7_certificates(file_data)
        return FileContents('pkcs7', certs)
    try:
        return FileContents('der', [x509.load_der_x509_certificate(file_data, default_backend())])
    except Exception as der_err:  # noqa: BLE001  # maybe a PKCS#7 DER
        try:
            return FileContents('der', pkcs7.load_der_pkcs7_certificates(file_data))
        except Exception:  # noqa: BLE001
            raise_if_not_der(der_err, labelled=False)
            raise der_err


def _digest(cert):
    return cert.fingerprint(hashes.SHA256()).hex()


def _names(certs):
    shown = '; '.join(c.subject.rfc4514_string() or f'serial {c.serial_number:x}' for c in certs[:_NAMED])
    return f'{shown} and {len(certs) - _NAMED} more' if len(certs) > _NAMED else shown


def _above(cert, others):
    """The certificates of *others* whose key signed *cert*: RFC 5280 chains by name, an identifier alone counts too."""
    aki = authority_key_identifier_hex(cert)
    return [c for c in others if c is not cert
            and (c.subject == cert.issuer or (aki and _ski(c) == aki)) and issued_by(cert, c)]


def _ski(cert):
    try:
        return cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest.hex(':').upper()
    except Exception:  # noqa: BLE001  # absent, or an extension that does not decode
        return None


def _is_ca(cert):
    """A CA by basicConstraints or keyCertSign, as the Smart Import has it; a self-signed certificate saying
    neither may be an old root."""
    try:
        ca = {type(e.value): e.value for e in cert.extensions
              if isinstance(e.value, (x509.BasicConstraints, x509.KeyUsage))}
    except Exception:  # noqa: BLE001
        return False
    basic, usage = ca.get(x509.BasicConstraints), ca.get(x509.KeyUsage)
    if (basic and basic.ca) or (usage and usage.key_cert_sign):
        return True
    return basic is None and usage is None and is_self_signed(cert)


def _pem_keys(file_data, password):
    """``(keys, first error, blocks)`` of the private keys of a PEM."""
    from services.import_service import KeyPasswordError, load_import_private_key
    from services.smart_import.parser import Attempts
    blocks = _distinct_blocks(file_data, is_private_key, MAX_KEYS, 'private keys')
    keys, error, attempts = [], None, Attempts()
    for block in blocks:
        try:
            keys.append(load_import_private_key(block, password, attempts))
        except FipsRestricted:
            raise
        except (MalformedKey, KeyPasswordError) as e:
            error = error or e
        except Exception:  # noqa: BLE001  # an unreadable key is said, never dropped
            error = error or MalformedKey('The private key in the file could not be read')
    return keys, error, len(blocks)


def read_bundle(file_data, filename, password=None, import_key=True):
    """The Bundle of an imported file, whatever the order of what it holds.

    The certificate retained is that of the private key; without one, the certificate that issued no other
    of the file, before any CA. Raises SeveralCertificates when that leaves more than one."""
    from services.import_service import refuse_unapproved_keys
    from utils.certificate_readability import require_readable_extensions
    refuse_too_large(file_data)
    refuse_eddsa_key(file_data, 'the imported file')
    contents = file_contents(file_data, filename, password)
    certs = list({_digest(c): c for c in contents.certs}.values())
    if not certs:
        raise ValueError('Could not parse certificate. Supported formats: PEM, DER, PKCS12 (.p12, .pfx), PKCS7 (.p7b)')
    if len(certs) > MAX_CERTIFICATES:
        raise SeveralCertificates(f'The file holds more than {MAX_CERTIFICATES} certificates: use the Smart Import')

    keys, error, blocks = ([contents.key] if contents.key else []), None, 0
    if contents.format == 'pem' and (import_key or len(certs) > 1):
        keys, error, blocks = _pem_keys(file_data, password)
    matched = [c for c in certs if any(private_key_matches(k, c) for k in keys)]
    cert = _retained(matched or certs, certs, keyed=bool(matched)) if len(certs) > 1 else certs[0]
    key = next((k for k in keys if private_key_matches(k, cert)), None)
    if import_key and key is None:
        if error is not None:
            raise error
        key = keys[0] if keys else None  # refused by the caller: it is not this certificate's
    if contents.format == 'pem' and not import_key:
        key = None

    require_readable_extensions(cert)
    refuse_unapproved_keys((cert, key))
    chain, waiting = [], [cert]
    others = [c for c in certs if c is not cert]
    while waiting:
        for signer in _above(waiting.pop(0), others):
            if signer not in chain:
                chain.append(signer)
                waiting.append(signer)
    return Bundle(cert, key, contents.format, chain, [c for c in others if c not in chain],
                  contents.unreadable, max(blocks - 1, 0) if import_key else 0)


def _retained(candidates, certs, keyed):
    """The one of *candidates* that issued no other certificate of the file, before any CA. *keyed*: they are
    those the private keys of the file match."""
    issuers = [signer for c in certs for signer in _above(c, certs)]
    finals = [c for c in candidates if c not in issuers] or candidates
    ends = [c for c in finals if not _is_ca(c)] or finals
    if len(ends) == 1:
        return ends[0]
    if keyed:
        shown = '; '.join(f'{c.subject.rfc4514_string()} (serial {c.serial_number:x}, until {c.not_valid_after_utc:%Y-%m-%d})'
                          for c in ends[:_NAMED]) + (f' and {len(ends) - _NAMED} more' if len(ends) > _NAMED else '')
        raise SeveralCertificates(
            f'The private keys of the file match several certificates: {shown}. Send only the one to import, with its '
            'key and its chain, or import them all with the Smart Import',
            [c.subject.rfc4514_string() for c in ends[:MAX_CERTIFICATES]])
    raise SeveralCertificates(
        f'The file holds several certificates that issued no other: {_names(ends)}. Send one of them with its '
        'chain, or its private key, or import them all with the Smart Import',
        [c.subject.rfc4514_string() for c in ends[:MAX_CERTIFICATES]])


def _spki(cert):
    from services.import_service import _spki_of
    try:
        return _spki_of(cert)
    except Exception:  # noqa: BLE001
        return None


def _stored_authorities(cert):
    """``(ids of the CAs holding the subject and key of *cert*, whether the trust store has them too)``."""
    from models import CA
    from models.truststore import TrustedCertificate
    name, spki = cert.subject.rfc4514_string(), _spki(cert)

    def same(pem):
        try:
            return any(held.subject == cert.subject and _spki(held) == spki
                       for held in x509.load_pem_x509_certificates(pem))
        except Exception:  # noqa: BLE001
            return False
    ski = _ski(cert)
    rows = {ca.id: ca for ca in (cas_by_ski(ski) if ski else []) + CA.query.filter(CA.subject == name).all()}
    cas = [ca.id for ca in rows.values() if ca.crt and same(base64.b64decode(ca.crt))]
    trusted = TrustedCertificate.query.filter(
        (TrustedCertificate.subject == name) | (TrustedCertificate.fingerprint_sha256 == _digest(cert))).all()
    return cas, any(same(row.certificate_pem.encode()) for row in trusted if row.certificate_pem)


class FileReport:
    """What the answer of an import says of the certificates of the file it did not store."""

    def __init__(self, bundle, readable_cas, reads_trust_store):
        """*readable_cas*: the ``read:cas`` scope of the caller. A CA it may not read is ``known: None``,
        stored or not, so the answer never tells which."""
        from auth.ca_scope import ALL, covers
        self.bundle, self.imported, self.chain = bundle, set(), None
        whole = readable_cas is ALL and reads_trust_store
        self.known, self.trusted = {}, []
        for cert in bundle.chain + [c for c in bundle.strays if _is_ca(c)]:
            cas, trusted = _stored_authorities(cert)
            seen = any(covers(readable_cas, i) for i in cas) or (trusted and reads_trust_store)
            self.known[_digest(cert)] = True if seen else False if whole else None
            # Kept out of the CAs for an account that reads the trust store only: ``imported`` would tell another
            if trusted and not cas and reads_trust_store:
                self.trusted.append(cert)

    def to_import(self):
        """The CAs of the chain an ``import_chain`` hands to the Smart Import; one the account sees in the
        trust store only stays there."""
        return [c for c in self.bundle.chain if c not in self.trusted]

    def file_cas(self):
        return [{'subject': c.subject.rfc4514_string(), 'fingerprint_sha256': _digest(c),
                 'in_chain': c in self.bundle.chain, 'known': self.known[_digest(c)],
                 'imported': _digest(c) in self.imported}
                for c in self.bundle.chain + self.bundle.strays if _digest(c) in self.known]

    def warnings(self):
        """``(sentences, details)``, the shape other imports answer with."""
        bundle, found = self.bundle, []

        def note(code, message, certs=()):
            found.append((message, {'code': code, 'message': message,
                                    **({'subjects': [c.subject.rfc4514_string() for c in certs]} if certs else {})}))
        left = [c for c in bundle.chain if not self.known[_digest(c)] and _digest(c) not in self.imported]
        if left:
            sure = all(self.known[_digest(c)] is False for c in left)
            note(CAS_NOT_IMPORTED,
                 ('The file holds CA certificates UCM does not have, and they were not imported: ' if sure else
                  'The file holds CA certificates that are not among those this account can read, and they were '
                  'not imported: ') + _names(left), left)
        strays = [c for c in bundle.strays if not self.known.get(_digest(c))]
        if strays:
            note(CERTIFICATES_IGNORED, 'Certificates of the file that are not in the chain of the one imported '
                 f'were ignored: {_names(strays)}', strays)
        if bundle.unreadable:
            note(BLOCKS_UNREADABLE, f'Certificate blocks of the file that could not be read: {bundle.unreadable}')
        if bundle.unused_keys:
            note(KEYS_IGNORED, 'Private keys of the file that are not the key of the certificate were ignored: '
                 f'{bundle.unused_keys}')
        texts, details = self.chain.notes() if self.chain else ([], [])
        return [*texts, *(message for message, _ in found)], [*details, *(d for _, d in found)]

    def tell(self, body):
        """Add the report to *body*, the JSON of a successful answer."""
        data = body.setdefault('data', {})
        texts, details = self.warnings()
        data['file_cas'] = self.file_cas()
        data['warnings'] = [*(data.get('warnings') or []), *texts]
        data['warning_details'] = [*(data.get('warning_details') or []), *details]
        if texts:
            body['message'] = '; '.join([body.get('message') or 'Imported', *texts])
        return body
