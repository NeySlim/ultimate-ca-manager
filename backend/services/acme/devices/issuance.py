"""What a device order may obtain: its key is the attested one, its names are the list entry's.

INVARIANT: of the CSR, the public key alone reaches the certificate. Everything else of it is
either checked here (its SAN) or ignored; the subject and SAN are built from :class:`AcmeDevice`.
"""
import logging
from typing import NamedTuple, Optional

from cryptography import x509
from cryptography.x509.oid import NameOID

from models import db
from models.acme_device import AcmeDevice
from services.acme.devices import config as device_config
from services.acme.devices.identifier import TYPE, identifier_of, permanent_identifier_name
from utils.datetime_utils import utc_now
from utils.spki_digest import public_key_sha256
from utils.signature_check import csr_signature_valid

logger = logging.getLogger(__name__)

NOT_LISTED = 'This device is not on the list of authorized devices'
CHANGED_SINCE_REQUEST = 'The entry of this device changed since the approval request'
CERT_TYPE = 'client_cert'


class DeviceWithdrawn(Exception):
    """The entry left the list, or was disabled, before the signature."""


class PosedNames(NamedTuple):
    """The names UCM sets on a device's certificate."""
    subject: x509.Name
    sans: list

    @property
    def cn(self) -> str:
        return self.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value

    @property
    def dns(self) -> list:
        return [n.value for n in self.sans if isinstance(n, x509.DNSName)]

    def described(self) -> list:
        """The names as an approver reads them, compared again when the approval issues."""
        return [f'CN={self.cn}', *(f'DNS:{n}' for n in self.dns),
                *(f'email:{n.value}' for n in self.sans if isinstance(n, x509.RFC822Name)),
                *(TYPE for n in self.sans if isinstance(n, x509.OtherName))]


def names_a_device(identifiers) -> bool:
    return any(isinstance(i, dict) and i.get('type') == TYPE for i in identifiers or ())


def authorized_device(identifier) -> Optional[AcmeDevice]:
    """The enabled entry of *identifier*, octet for octet."""
    if not isinstance(identifier, str) or '\x00' in identifier:
        return None
    device = AcmeDevice.query.filter_by(identifier=identifier).populate_existing().first()
    if device is None or not device.enabled or device.identifier != identifier:
        return None
    return device


def posed_names(device: AcmeDevice, identifier_in_san: bool) -> PosedNames:
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, device.name)])
    sans = [x509.DNSName(v) for v in device.dns_names] + [x509.RFC822Name(v) for v in device.emails]
    if identifier_in_san:
        sans.append(permanent_identifier_name(device.identifier))
    return PosedNames(subject, sans)


def _describe(name) -> str:
    """The type of a SAN entry, and its OID, never its value."""
    if isinstance(name, x509.OtherName):
        return f'otherName ({name.type_id.dotted_string})'
    return type(name).__name__


def _comparable(name):
    if isinstance(name, x509.DNSName):
        return 'dns', name.value.lower().rstrip('.')
    if isinstance(name, x509.RFC822Name):
        local, _at, domain = name.value.rpartition('@')
        return 'email', local, domain.lower()
    return None


def csr_refusal(order, csr) -> Optional[str]:
    """Why *csr* cannot be issued on the device *order* (badCSR), or None: its key must be the
    attested one, and any name it asks for one the certificate may carry. Nothing else is asked."""
    from utils.csr_extensions import requested_san
    from utils.request_names import RequestRejected
    attested = [a.attested_key_sha256 for a in order.authorizations]
    try:
        held = public_key_sha256(csr.public_key())
    except Exception:  # noqa: BLE001 - a key type this build cannot load
        held = None
    if len(attested) != 1 or not attested[0] or held != attested[0]:
        return "The CSR's key is not the key the device attested"
    if not csr_signature_valid(csr):
        return 'CSR signature is invalid (proof-of-possession failed)'
    try:
        asked = requested_san(csr)
    except RequestRejected as exc:
        return str(exc)
    logger.info('ACME device order %s: SAN of the CSR: %s', order.order_id,
                ', '.join(_describe(n) for n in asked) or 'none')
    device = authorized_device(order.device_identifier)
    if device is None:
        return None  # order_refusal says so
    allowed = {_comparable(n) for n in posed_names(device, False).sans}
    refused = [n for n in asked if identifier_of(n) != order.device_identifier
               and (_comparable(n) is None or _comparable(n) not in allowed)]
    if refused:
        kinds = ', '.join(dict.fromkeys(_describe(n) for n in refused))
        return ("The CSR asks for a subjectAltName that is neither the device's identifier nor a name of its "
                f'entry: {kinds}')
    return None


def order_refusal(order) -> Optional[str]:
    """Why no certificate can be issued on the device *order* whatever its CSR, or None."""
    from models.certificate_template import CertificateTemplate
    from services.template_service import allowed_san_types, san_type_of, san_type_refusal
    config = device_config.load()
    if not config.enabled:
        return device_config.DISABLED
    device = authorized_device(order.device_identifier)
    if device is None:
        return NOT_LISTED
    template_id = device_config.issuance_params(order.profile).get('template_id')
    template = db.session.get(CertificateTemplate, template_id) if template_id else None
    if template is None:
        return None
    names = posed_names(device, config.identifier_in_san)
    return san_type_refusal(allowed_san_types(template), [san_type_of(n) for n in names.sans], template.name)


def claim_for_issuance(order):
    """``order_names``, the entry held until the transaction that stores the certificate ends: a
    removal waits for it, or is seen here. An UPDATE, as SQLite has no FOR UPDATE."""
    held = AcmeDevice.query.filter_by(identifier=order.device_identifier, enabled=True).update(
        {'last_issued_at': utc_now(), 'updated_at': AcmeDevice.updated_at}, synchronize_session=False)
    if held != 1:
        raise DeviceWithdrawn(NOT_LISTED)
    return order_names(order)


def order_names(order):
    """``(entry, PosedNames)`` of the device *order*; DeviceWithdrawn when it left the list."""
    device = authorized_device(order.device_identifier)
    if device is None:
        raise DeviceWithdrawn(NOT_LISTED)
    return device, posed_names(device, device_config.load().identifier_in_san)
