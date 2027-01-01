"""
OPNsense Import API
Handles testing connection and importing CAs/Certs from OPNsense
"""
import base64
import json
import logging
from contextlib import contextmanager
import requests
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import ExtensionOID
from utils.cert_issuer import is_self_signed, stored_private_key_matches
from flask import Blueprint, request, g
from auth.ca_scope import ALL, covers, read_scope_of, request_in_scope, scope_of
from auth.unified import require_auth, has_permission
from models import db, CA, Certificate
from models.ca_parent_lock import PARENT_GONE, ParentGone
from utils.response import success_response, error_response, test_passed_response, test_verdict_response
from utils.db_transaction import DEADLOCK_RETRY, is_deadlock, safe_commit
from utils.cooperative import give_turn
from utils.key_codec import MalformedKey, load_pem_bytes, load_private_key_any, store_pem_bytes
from utils.key_cost import PREVIEWED, READ, KeyBudget, RequestTooCostly, check_rsa
from fips_mode import FipsRestricted
from utils.key_type import weak_ca_key_refusal
from utils.certificate_readability import stored_pem_refusal
from utils.safe_requests import create_session
from utils.ssrf_protection import (
    HostUnresolvable, pin_host, validate_url_not_cloud_metadata, validated_addresses)
from services.audit_service import AuditService
from services.import_service import ImportConflict, attach_to_revoke, new_ca_refusal
from services.ca import cross_certs, parent_confirmation
from services.cert.issued_lookup import apply_persisted_revocation

# Setup logging
logger = logging.getLogger(__name__)

bp = Blueprint('import_opnsense', __name__)

# How long a call to the appliance may take. Named rather than inline so a
# test can reach an unreachable host without waiting the full ten seconds.
REQUEST_TIMEOUT_SECONDS = 10
# CAs and certificates one import stores
MAX_ITEMS = 1000


def _clean(value):
    return value.strip() if isinstance(value, str) else value


def _item_id(row):
    return row.get('uuid') or row.get('refid') or ''


def _refid(row):
    # OPNsense references certificates by refid/caref internally. uuid is only
    # the MVC API row identifier and must not be stored as UCM's refid.
    return row.get('refid') or row.get('uuid') or ''


def _display_name(row, default):
    return row.get('descr') or row.get('name') or row.get('commonname') or default


def _encoded_cert(row):
    if row.get('crt'):
        return row.get('crt')
    if row.get('crt_payload'):
        return base64.b64encode(row['crt_payload'].encode('utf-8')).decode('ascii')
    return ''


def _encoded_private_key(row):
    if row.get('prv'):
        return store_pem_bytes(row.get('prv'))
    if row.get('prv_payload'):
        return store_pem_bytes(row['prv_payload'].encode('utf-8'))
    return None


def _decoded_private_key(row):
    """The PEM of the key ``_encoded_private_key`` stores for an OPNsense row, or None when it
    carries none. A ``prv`` that is not base64 comes back as it is: it is a key that cannot be read."""
    if row.get('prv'):
        try:
            return base64.b64decode(row['prv'])
        except ValueError:
            return row['prv']
    return row.get('prv_payload') or None


def _refused_key(row, new_ca):
    """Why the private key of an appliance row is not taken, None without one or for one the row's own
    checks judge. The primes of the key of a *new_ca* are checked here, once, before the import writes
    anything: the later readings of a key skip them."""
    key = _decoded_private_key(row)
    if not key:
        return None
    give_turn()
    try:
        loaded = load_private_key_any(key, budget=KeyBudget(PREVIEWED))
    except (MalformedKey, RequestTooCostly) as e:
        return str(e)
    except Exception:  # unreadable or encrypted
        return None
    if new_ca:
        try:
            check_rsa(loaded, KeyBudget())
        except ValueError:
            return 'Invalid private key'
    return None


def _signing_parent(ca):
    """The caref of the stored CA whose key signed *ca*'s certificate, None for a root or an unknown parent."""
    from services.import_service import relink_parent_caref
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    except ValueError:
        return None
    return relink_parent_caref(cert, None, exclude_ca_id=ca.id)




def _message(kind, type_, name, code, text, params=None, held=None):
    """One typed report entry (#504): kind refused, held or note; ``text`` is the line of ``errors``."""
    return {'kind': kind, 'type': type_, 'name': name, 'code': code, 'params': params or {},
            'text': text, 'held': held}


def _held_ca_ref(ca):
    """The CA holding a row, named only within the caller's read:cas scope."""
    return {'id': ca.id, 'name': ca.descr} if covers(read_scope_of('read:cas'), ca.id) else None


def _held_certificate_ref(cert):
    """The certificate holding a row, named only when read:certificates covers its CA."""
    ca = CA.query.filter_by(refid=cert.caref).first() if cert.caref else None
    readable = covers(read_scope_of('read:certificates'), ca.id if ca is not None else None)
    return {'id': cert.id, 'name': cert.descr} if readable else None


def _held_message(held, ca_data, label):
    """The row whose certificate *held* has already, named only within the caller's read:cas scope."""
    message = (f"CA '{label}' is already held as '{held.descr}' (ID {held.id})"
               if covers(read_scope_of('read:cas'), held.id) else f"CA '{label}' is already held")
    code = 'ca_held'
    if _encoded_private_key(ca_data) and not held.has_private_key:
        message += "; its private key was not imported, the CA's key import stores it"
        code = 'ca_held_key_skipped'
    return _message('held', 'ca', label, code, message, held=_held_ca_ref(held))


def _keep_attached_key(ca, entry, name, stats):
    """Store the key an OPNsense cross entry carries (the counterpart's own) under the guards of the key import;
    *name* is the row's label in the report. Returns True when stored; the caller audits after its commit."""
    key = _encoded_private_key(entry)
    if not key:
        return
    label = f"Private key of cross-certificate '{name}' not imported: CA '{ca.descr}'"

    def note(code, text, **params):
        stats['messages'].append(_message('note', 'ca', name, code, text,
                                          dict(params, target=ca.descr)))
    if ca.offline or ca.hsm_key_id or ca.is_pending:
        note('cross_key_unavailable', f"{label} is offline, HSM-bound or awaiting its certificate")
        return
    try:
        loaded = load_private_key_any(load_pem_bytes(key), budget=KeyBudget(READ))
    except Exception:
        note('cross_key_unreadable', f"{label}: the key could not be read")
        return
    weak = weak_ca_key_refusal(loaded)
    if weak:
        note('cross_key_weak', f"{label}: {weak}", reason=weak)
        return
    cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
    if ca.prv:
        if stored_private_key_matches(ca.prv, cert) is not True or \
                stored_private_key_matches(key, cert) is not True:
            note('cross_key_conflict', f"{label} already has a different key")
        return
    if stored_private_key_matches(key, cert) is not True:
        note('cross_key_mismatch', f"{label}: the key does not match its certificate")
        return
    ca.prv = key
    return True


class _RowRefused(Exception):
    """An appliance row refused: reported, nothing of it kept, the other rows go on."""

    def __init__(self, message, code, **params):
        super().__init__(message)
        self.code, self.params = code, params


class _RowHeld(Exception):
    """The waiting CA took this very certificate meanwhile: the row is skipped, its leaves land on that CA."""

    def __init__(self, message, ca, target):
        super().__init__(message)
        self.ca, self.target = ca, target


def _pending_refusal_code(error):
    """The report code of a refused installation on a waiting CA."""
    from services import import_service as s
    for kind, code in ((s.CAOffline, 'pending_offline'), (s.CAKeyChanged, 'pending_key_changed'),
                       (s.CAChangedMeanwhile, 'pending_changed'), (s.CADeletedDuringImport, 'pending_deleted'),
                       (s.LaterCertificateHeld, 'pending_later_held')):
        if isinstance(error, kind):
            return code
    return 'pending_refused'


def _complete_pending_ca(ca_data, label, crt, username, deferreds):
    """The CA of the caller's write:cas scope waiting for this row's certificate, once installed
    on it in a savepoint (#504); None when none waits, or when the row is a cross-certificate of a
    CA holding one. _RowRefused rather than a keyless copy when the row cannot complete it."""
    from services.ca.deferred import Deferred
    from services import import_service
    cert_pem = base64.b64decode(crt)
    cert = x509.load_pem_x509_certificate(cert_pem)
    try:
        pending = import_service.find_pending_ca_for_certificate(cert, scope_of('write:cas'))
    except import_service.AmbiguousImportTarget as e:
        raise _RowRefused(f"CA '{label}' not imported: {e}", 'ambiguous_target', reason=str(e)) from e
    if pending is None:
        return None
    stored = import_service._record_identity(pending)[0] if pending.crt else None
    if stored is not None and import_service.refused_as_cross_certificate(pending, stored, cert):
        return None
    waiting_name, had_key = pending.descr, pending.has_private_key
    key = _encoded_private_key(ca_data)
    if key:
        weak = weak_ca_key_refusal(_decoded_private_key(ca_data))
        if weak:
            raise _RowRefused(f"CA '{label}' not installed on '{waiting_name}': {weak}", 'pending_weak_key',
                              target=waiting_name, reason=weak)
        if stored_private_key_matches(key, cert) is not True:
            raise _RowRefused(f"CA '{label}' not installed on '{waiting_name}': "
                              "its private key does not match its certificate", 'pending_key_mismatch',
                              target=waiting_name)
    deferred = Deferred()
    try:
        with db.session.begin_nested():
            _, warnings, _ = import_service.install_on_pending_ca(
                pending, cert_pem, username, encrypted_prv=key, deferred=deferred, refuse_earlier=True)
    except import_service.CertificateAlreadyHeld as e:
        # Installed meanwhile by another request: nothing written, nothing completed, no audit kept
        shown = f" (ID {pending.id})" if covers(read_scope_of('read:cas'), pending.id) else ''
        raise _RowHeld(f"CA '{label}' is already held as '{waiting_name}'{shown}", pending, waiting_name) from e
    except FipsRestricted:
        raise
    except ValueError as e:  # refused certificate, unreachable key, later certificate held: never a copy
        raise _RowRefused(f"CA '{label}' not installed on '{waiting_name}': {e}", _pending_refusal_code(e),
                          target=waiting_name, reason=str(e)) from e
    deferreds.append(deferred)
    texts, _details = import_service.keyless_duplicate_warnings(pending, read_scope_of('read:cas'))
    # deferred.was_pending is read under the CA row lock: another request may have completed it before
    return pending, warnings + texts, bool(key) and not had_key, deferred


def _held_ca(cert_info, crt):
    """The stored CA holding this certificate, as the smart import finds it: a self-signed record of
    its SKI, any record of its SKI for a certificate that is not self-signed, then the identity."""
    from services.smart_import.validator import find_existing_cert_by_identity
    self_signed = _is_self_signed(crt)
    if cert_info['ski']:
        same_ski = CA.query.filter_by(ski=cert_info['ski']).order_by(CA.id).all()
        held = next((c for c in same_ski if c.crt and _is_self_signed(c.crt)), None)
        if held is None and not self_signed and same_ski:
            held = same_ski[0]
        if held is not None:
            return held
    return find_existing_cert_by_identity(CA, cert_info['serial_number'], cert_info['issuer'],
                                          base64.b64decode(crt).decode('ascii', 'replace'))


def _complete_pending_csr(cert_data, label, crt, caref, username):
    """The pending request this row's certificate was issued for, completed in the import's
    transaction (#341); None when no request the caller may reach waits for its key."""
    from services.import_service import find_pending_csr_for_certificate
    from services.cert_service import CertificateService
    cert_pem = base64.b64decode(crt)
    cert = x509.load_pem_x509_certificate(cert_pem)
    pending = find_pending_csr_for_certificate(cert)
    if pending is None:
        return None
    if scope_of('write:certificates') is not ALL and not request_in_scope(pending, 'read:csrs'):
        return None
    key = _encoded_private_key(cert_data)
    key_pem = _decoded_private_key(cert_data) if key and stored_private_key_matches(key, cert) is True else None
    if isinstance(key_pem, str):
        key_pem = key_pem.encode()
    return CertificateService.complete_external_csr(
        pending, cert, cert_pem, caref=caref, key_pem=key_pem, username=username, commit=False)


def _preview_fields(row):
    # The preview is read only and never fails the connection test: a row it cannot judge has no status
    try:
        with db.session.begin_nested():
            found = _preview_status(row)
    except Exception as exc:
        logger.warning(f"OPNsense preview skipped a CA row: {exc}")
        return {}
    return {} if found is None else {'status': found[0], 'target': found[1]}


def _preview_status(row):
    """What the import does with this CA row for the caller, read only: ``('completes', name)`` for a
    CA of its write:cas scope waiting for the certificate, ``('held', name or None)`` for a CA held,
    named within its read:cas scope; None for a new CA, a cross-certificate or an unreadable row."""
    from services import import_service
    crt = _encoded_cert(row)
    if not crt or stored_pem_refusal(crt) or not has_permission('write:cas', g.permissions):
        return None
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(crt))
        pending = import_service.find_pending_ca_for_certificate(cert, scope_of('write:cas'))
    except (ValueError, import_service.AmbiguousImportTarget):
        return None
    if pending is not None:
        stored = import_service._record_identity(pending)[0] if pending.crt else None
        if stored is None or not import_service.refused_as_cross_certificate(pending, stored, cert):
            return 'completes', pending.descr
    held = CA.query.filter_by(refid=_refid(row)).first() if _refid(row) else None
    if held is None:
        if cross_certs.self_signed_counterpart(cert) is not None:
            return None
        held = _held_ca(_parse_cert(crt), crt)
    if held is None:
        return None
    return 'held', held.descr if covers(read_scope_of('read:cas'), held.id) else None


def _is_self_signed(encoded_crt):
    try:
        return is_self_signed(x509.load_pem_x509_certificate(base64.b64decode(encoded_crt)))
    except Exception:
        return False


def _entry_issuer_refid(ca, encoded_crt):
    """The refid of the stored CA that signed the appliance entry's certificate:
    *ca*, the one the entry names, when its key verifies it, else whichever stored
    CA does; None when none does (the entry's caref is only a claim)."""
    from utils.cert_issuer import ca_signed, signing_ca_for
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(encoded_crt))
    except Exception:
        return None
    if ca_signed(ca, cert):
        return ca.refid
    signer = signing_ca_for(cert)
    return signer.refid if signer else None


def _parse_cert(encoded_crt):
    info = {
        'subject': '',
        'issuer': '',
        'serial_number': '',
        'valid_from': None,
        'valid_to': None,
        'ski': None,
        'aki': None,
        'san_dns': [],
        'san_ip': [],
        'san_email': [],
        'san_uri': [],
    }
    if not encoded_crt:
        return info

    try:
        cert_pem = base64.b64decode(encoded_crt)
        cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
        info.update({
            'subject': cert.subject.rfc4514_string(),
            'issuer': cert.issuer.rfc4514_string(),
            'serial_number': str(cert.serial_number),
            'valid_from': cert.not_valid_before_utc.replace(tzinfo=None),
            'valid_to': cert.not_valid_after_utc.replace(tzinfo=None),
        })
        try:
            ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
            info['ski'] = ext.value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass
        try:
            ext = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
            if ext.value.key_identifier:
                info['aki'] = ext.value.key_identifier.hex(':').upper()
        except x509.ExtensionNotFound:
            pass
        try:
            ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name in ext.value:
                if isinstance(name, x509.DNSName):
                    info['san_dns'].append(name.value)
                elif isinstance(name, x509.IPAddress):
                    info['san_ip'].append(str(name.value))
                elif isinstance(name, x509.RFC822Name):
                    info['san_email'].append(name.value)
                elif isinstance(name, x509.UniformResourceIdentifier):
                    info['san_uri'].append(name.value)
        except x509.ExtensionNotFound:
            pass
    except Exception as e:
        logger.warning(f"Failed to parse OPNsense certificate: {e}")
    return info


def _canonical_host(host):
    """The host written the way the HTTP client will resolve it, or None.

    The deny-list resolves through `socket.getaddrinfo`, which converts a
    unicode name with IDNA 2003; urllib3 converts it with IDNA 2008. The two
    disagree: the name `fa` followed by a sharp s and `.example.com` is
    `fass.example.com` for one and `xn--fa-hia.example.com` for the other. A
    caller owning both records has a name checked as one host and reached as
    another, with no hostile resolver and no race -- the very shape of defect
    this function exists to close, one notch further along.

    So the name is converted once, here, with the encoder the client uses,
    and everything downstream works on the converted form. Addresses are left
    alone: they are not names, and the converter refuses them.
    """
    import ipaddress
    import re

    if not isinstance(host, str):
        # `_clean` hands back a non-string unchanged, and the caller would
        # have met an AttributeError and a server error rather than a
        # refusal naming the field.
        return None

    given = host.strip()
    if not given:
        return None

    bracketed = given.startswith('[') and given.endswith(']')
    bare = given[1:-1] if bracketed else given
    try:
        address = ipaddress.ip_address(bare)
    except ValueError:
        if bracketed:
            # Brackets mean an address literal. Dropping them and treating
            # the contents as a name would make the checked string differ
            # from the requested one all over again.
            return None
    else:
        if getattr(address, 'scope_id', None):
            # A zone identifier names an interface of this machine, which an
            # appliance's address has no business carrying, and it makes the
            # checked value differ from the reached one twice over: since
            # Python 3.9 two addresses differing only by their zone are
            # unequal, so `fd00:ec2::254%251` is not the metadata address as
            # far as the deny-list is concerned, while the client decodes the
            # zone as RFC 6874 asks and hands the resolver `fd00:ec2::254%1`,
            # which is exactly it.
            return None
        return f'[{address}]' if address.version == 6 else str(address)

    if bare.isascii():
        canonical = bare.lower()
    else:
        try:
            import idna
            canonical = idna.encode(bare.lower(), strict=True,
                                    std3_rules=True).decode()
        except Exception:
            return None

    # Letters, digits, hyphens, dots, and the underscore that internal
    # networks use. Written down rather than left to the resolver: the HTTP
    # client percent-decodes the authority and `urlparse` does not, so
    # `a%2eb.example.test` is one name for the check above and another for
    # the connection. Nothing reachable comes of it today, because the C
    # library refuses a name outside this set without asking anyone, but the
    # invariant belongs in the code rather than in whichever resolver the
    # image happens to ship.
    if not re.fullmatch(r'[A-Za-z0-9._-]+', canonical):
        return None
    return canonical


def _appliance_base_url(host, port, as_test=False):
    """The URL the appliance will actually be asked for, or a refusal.

    Both routes checked `https://{host}` against the deny-list and then
    connected to `https://{host}:{port}`. Those are two different strings, and
    the port arrives from the request body: an authority accepts far more than
    a number, so `443@169.254.169.254` turns everything before the `@` into
    userinfo and the address after it into the host. The deny-list saw the
    name that was typed and the connection went to the metadata service, in a
    single request, under a permission the operator role holds.

    So the port is required to be a port, the host to be nothing but a host
    written the way the client will resolve it, and the deny-list is asked
    about the URL that will be requested rather than about a prefix of it.

    With `as_test`, a host the DNS does not resolve is a failed test (unreachable).

    Returns ((base_url, pin), None) or (None, error response), where `pin`
    is the host and the addresses it was vetted on: the name is resolved once
    here, and the connection is made to what was vetted rather than to
    whatever a second lookup answers.
    """
    from urllib.parse import urlparse

    try:
        number = int(str(port).strip())
    except (TypeError, ValueError):
        return None, error_response(
            'Port must be a number between 1 and 65535', 400)
    if not 1 <= number <= 65535:
        return None, error_response(
            'Port must be a number between 1 and 65535', 400)

    malformed = error_response(
        'Host must be a hostname or an IP address, without a port, a path '
        'or credentials', 400)

    canonical = _canonical_host(host)
    if canonical is None:
        return None, malformed

    base_url = f"https://{canonical}:{number}"
    try:
        parsed = urlparse(base_url)
        # `hostname` is lower-cased and stripped of its brackets, so an
        # address literal is compared without them on both sides.
        if (parsed.hostname != canonical.strip('[]') or parsed.port != number
                or parsed.username or parsed.password or parsed.path):
            return None, malformed
    except ValueError:
        # A bracketed value that is not an address: urlparse raises rather
        # than answering, and the caller would have seen a server error.
        return None, malformed

    try:
        # By name first: `validated_addresses` judges the addresses a name
        # resolves to, and the deny-list also knows a handful of names that
        # are metadata endpoints whatever they resolve to. Nothing is reachable
        # without this -- those names answer addresses the next check refuses
        # anyway, and a name that does not resolve fails closed -- but losing
        # the layer would not have shown up anywhere.
        validate_url_not_cloud_metadata(base_url)
        pin = validated_addresses(base_url)
    except ValueError as exc:
        if as_test and isinstance(exc, HostUnresolvable):
            return None, test_verdict_response(f'Connection failed: {exc}', reason='unreachable')
        logger.warning(f"OPNsense SSRF blocked: {exc}")
        return None, error_response(
            'OPNsense host must not target cloud metadata services or '
            'loopback', 400)

    return (base_url, pin), None


@contextmanager
def _pinned(pin):
    """Hold connections to the addresses the host was vetted on.

    Required rather than optional: a default of `None` is the exact shape a
    future caller's omission would take, and nothing downstream would notice
    -- the client would simply resolve the name again.
    """
    host, addresses = pin
    with pin_host(host, addresses):
        yield


class NotAnInventory(Exception):
    """The appliance answered 200 with something other than the trust API's JSON object."""


def _fetch_rows(session, base_url, api_key, api_secret, resource, pin):
    # Redirects are not followed: the appliance answers JSON on its API, so a
    # 3xx there is not a normal condition, and walking it would read the
    # answer of a host the deny-list never saw as if it were the appliance's
    # inventory of certificates and keys. The refusal names where it was
    # being sent, because an operator behind a reverse proxy needs to know
    # that is what happened.
    url = f"{base_url}/api/trust/{resource}/search"
    # Connected to the addresses the deny-list was shown, not to whatever a
    # second lookup answers: the name is resolved once, when it is vetted,
    # and the connection is held to that answer for the length of the call.
    with _pinned(pin):
        response = session.get(
            url,
            auth=(api_key, api_secret),
            timeout=REQUEST_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
    if response.status_code in (301, 302, 303, 307, 308):
        location = response.headers.get('Location', '(no Location header)')
        raise requests.HTTPError(
            f"The appliance redirected {url} to {location}; the import reads "
            "the API of the host it was given, and does not follow it "
            "elsewhere")
    if response.status_code != 200:
        raise requests.HTTPError(f"API returned status {response.status_code}", response=response)
    # A 200 that is not the API's JSON object (a login page, a proxy's error page) is not an inventory
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise NotAnInventory(f"{url} answered 200 without the API's JSON; check the host and port")
    rows = body.get('rows') or []
    # The inventory is a list of objects; anything else is not the API's answer either
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise NotAnInventory(f"{url} answered 200 without a list of rows; check the host and port")
    return rows


@bp.route('/api/v2/import/opnsense/test', methods=['POST'])
@require_auth(['write:certificates'])
def test_connection():
    """
    Test connection to OPNsense and fetch available CAs/Certificates
    
    POST /api/v2/import/opnsense/test
    Body: {
        "host": "192.168.1.1",
        "port": 443,
        "api_key": "xxx",
        "api_secret": "xxx",
        "verify_ssl": true
    }
    
    Returns: {
        "success": true,
        "items": [
            {
                "id": "1",
                "type": "CA" | "Certificate",
                "name": "Root CA",
                "subject": "CN=Root CA",
                "issuer": "CN=Root CA",
                "validUntil": "2034-02-15",
                "serialNumber": "01:02:03...",
                "selected": true,
                "status": "completes" | "held",  # CA rows the import does not create
                "target": "Pending CA"  # the CA completed or held, null when out of read:cas scope
            }
        ],
        "stats": {
            "cas": 2,
            "certificates": 5
        }
    }
    """
    data = request.get_json() or {}
    
    # Extract connection details
    host = _clean(data.get('host'))
    port = data.get('port', 443)
    api_key = _clean(data.get('api_key'))
    api_secret = _clean(data.get('api_secret'))
    verify_ssl = data.get('verify_ssl', True)

    logger.info(f"OpnSense test connection: host={host}, port={port}, verify_ssl={verify_ssl}")
    if not verify_ssl:
        logger.warning(
            "OPNsense test connection with TLS verification DISABLED by "
            "request. API credentials travel over a MITM-able channel"
        )
    
    if not all([host, api_key, api_secret]):
        logger.warning(f"OpnSense test failed: missing required fields")
        return error_response("Missing required fields: host, api_key, api_secret", 400)
    
    # Narrow SSRF guard — OPNsense is by design a LAN firewall (RFC1918).
    # Block only cloud metadata + loopback, on the URL actually requested.
    checked, refusal = _appliance_base_url(host, port, as_test=True)
    if refusal is not None:
        return refusal
    base_url, pin = checked
    
    try:
        session = create_session(verify_ssl=verify_ssl)

        items = []

        ca_rows = _fetch_rows(session, base_url, api_key, api_secret, 'ca', pin)
        for row in ca_rows:
            item_id = _item_id(row)
            if not item_id:
                continue
            items.append({
                "id": item_id,
                "refid": _refid(row),
                "type": "CA",
                "name": _display_name(row, 'Unknown CA'),
                "subject": row.get('commonname') or row.get('name') or '',
                "issuer": row.get('caref', ''),
                "validUntil": row.get('valid_to') or row.get('validto_time') or '',
                "serialNumber": row.get('serial', ''),
                "selected": True,
                **_preview_fields(row),
            })

        cert_rows = _fetch_rows(session, base_url, api_key, api_secret, 'cert', pin)
        for row in cert_rows:
            item_id = _item_id(row)
            if not item_id:
                continue
            items.append({
                "id": item_id,
                "refid": _refid(row),
                "type": "Certificate",
                "name": _display_name(row, 'Unknown Certificate'),
                "subject": row.get('commonname') or row.get('name') or '',
                "issuer": row.get('caref', ''),
                "validUntil": row.get('valid_to') or row.get('validto_time') or '',
                "serialNumber": row.get('serial', ''),
                "selected": True
            })
        
        logger.info(f"OpnSense test successful: {len(ca_rows)} CAs, {len(cert_rows)} certificates")
        return test_passed_response(
            f"Connected: {len(ca_rows)} CA(s), {len(cert_rows)} certificate(s)",
            data={"items": items, "stats": {"cas": len(ca_rows), "certificates": len(cert_rows)}})

    except requests.exceptions.Timeout:
        logger.error(f"OpnSense connection timeout: {host}:{port}")
        return test_verdict_response("Connection timeout. Check host and port.", reason='timeout')

    # SSLError MUST precede ConnectionError (it is a subclass): the generic
    # handler's "Check host and port." misdiagnoses a certificate failure —
    # the exact case verify-by-default makes common on a stock self-signed
    # OPNsense GUI. Wording matches api/v2/sso/connection_tests.py, naming
    # this form's actual checkbox.
    except requests.exceptions.SSLError as e:
        logger.error(f"OpnSense TLS certificate verification failed: {host}:{port}: {e}")
        return test_verdict_response(
            "SSL certificate verification failed. Enable 'Ignore SSL "
            "certificate (self-signed)' or install a certificate trusted "
            "by UCM on the OPNsense GUI.", reason='tls')

    except requests.exceptions.ConnectionError:
        logger.error(f"OpnSense connection failed: {host}:{port}")
        return test_verdict_response("Connection failed. Check host and port.", reason='unreachable')

    except requests.exceptions.HTTPError as e:
        # The appliance answered, but not with its inventory: refused key, redirect, error page
        status = getattr(e.response, 'status_code', None)
        logger.error(f"OpnSense API refused the test: {host}:{port}: {e}")
        return test_verdict_response(str(e), reason='auth' if status in (401, 403) else 'failed')

    except NotAnInventory as e:
        logger.error(f"OpnSense test: {host}:{port}: {e}")
        return test_verdict_response(str(e), reason='failed')

    except Exception as e:
        logger.exception(f"OpnSense test error: {str(e)}")
        return error_response("Internal error during connection test", 500)


@bp.route('/api/v2/import/opnsense/import', methods=['POST'])
@require_auth(['write:certificates'])
def import_items():
    """
    Import selected CAs and Certificates from OPNsense
    
    POST /api/v2/import/opnsense/import
    Body: {
        "host": "192.168.1.1",
        "port": 443,
        "api_key": "xxx",
        "api_secret": "xxx",
        "verify_ssl": true,
        "items": ["uuid1", "uuid2", ...]
    }
    
    Returns: {
        "success": true,
        "imported": {
            "cas": 2,
            "certificates": 3
        },
        "cas_completed": 0,
        "skipped": 1,
        "errors": [],
        "messages": []
    }
    """
    data = request.get_json() or {}
    
    # Extract connection details
    host = _clean(data.get('host'))
    port = data.get('port', 443)
    api_key = _clean(data.get('api_key'))
    api_secret = _clean(data.get('api_secret'))
    verify_ssl = data.get('verify_ssl', True)
    items = data.get('items', [])

    logger.info(f"OpnSense import: host={host}, port={port}, items_count={len(items)}")
    if not verify_ssl:
        logger.warning(
            "OPNsense import with TLS verification DISABLED by request. "
            "API credentials and fetched private keys travel over a "
            "MITM-able channel"
        )
    
    if not all([host, api_key, api_secret]):
        logger.warning("OpnSense import failed: missing required fields")
        return error_response("Missing required fields", 400)
    
    # Narrow SSRF guard — OPNsense is LAN firewall, RFC1918 expected. Asked
    # about the URL that will be requested, port included.
    checked, refusal = _appliance_base_url(host, port)
    if refusal is not None:
        return refusal
    base_url, pin = checked
    
    if items is None:
        logger.warning("OpnSense import failed: no items specified")
        return error_response("No items selected for import", 400)
    
    # Fetch data from OPNsense
    session = create_session(verify_ssl=verify_ssl)
    
    stats = {
        "cas_imported": 0,
        "cas_skipped": 0,
        "certs_imported": 0,
        "certs_skipped": 0,
        # Typed report entries; the response's errors are their texts, in the same order (#504)
        "messages": []
    }
    # Announced once committed: certificate.imported per row created
    created_certs = []
    
    try:
        ca_rows = _fetch_rows(session, base_url, api_key, api_secret, 'ca', pin)
        cert_rows = _fetch_rows(session, base_url, api_key, api_secret, 'cert', pin)

        selected_ids = set(items)
        if not selected_ids:
            selected_ids = {_item_id(row) for row in ca_rows + cert_rows if _item_id(row)}

        if len(selected_ids) > MAX_ITEMS:
            return error_response(f'Too many items: at most {MAX_ITEMS} per import, select fewer', 413)

        all_cas = {}
        all_certs = {}

        for row in ca_rows:
            all_cas[_item_id(row)] = row

        for row in cert_rows:
            all_certs[_item_id(row)] = row

        ca_selected = any(item_id in all_cas for item_id in selected_ids)
        if ca_selected and not has_permission('write:cas', g.permissions):
            return error_response('write:cas permission required to import CAs', 403)

        for kind, rows, skipped in (('ca', all_cas, 'cas_skipped'), ('certificate', all_certs, 'certs_skipped')):
            for item_id in selected_ids & rows.keys():
                new_ca = kind == 'ca' and CA.query.filter_by(refid=_refid(rows[item_id])).first() is None
                refused = _refused_key(rows[item_id], new_ca)
                if refused:
                    label = _display_name(rows[item_id], item_id)
                    stats[skipped] += 1
                    stats['messages'].append(_message(
                        'refused', kind, label, 'key_refused',
                        f"{'CA' if kind == 'ca' else 'Certificate'} '{label}' not imported: {refused}",
                        {'reason': refused}))
                    del rows[item_id]

        # Import CAs first so certificate caref links can resolve in the same transaction;
        # self-signed ones before their cross-certificates, which attach to them.
        created_cas = []
        completed_cas = []
        attached_cross = []
        keys_stored = []
        attached_refids = {}
        parent_notes = {}  # completion warnings about the parent, by CA id: void once the CA is chained
        # Audits and work (files, sessions, ca.updated) of the completed CAs, played after the commit
        deferreds = []
        completed_csrs = []
        username = g.current_user.username
        stats['cas_completed'] = 0
        for item_id in sorted((i for i in selected_ids if i in all_cas),
                              key=lambda i: not _is_self_signed(_encoded_cert(all_cas[i]))):

            ca_data = all_cas[item_id]
            ca_refid = _refid(ca_data)
            crt = _encoded_cert(ca_data)

            label = _display_name(ca_data, item_id)
            if not ca_refid or not crt:
                stats['cas_skipped'] += 1
                stats['messages'].append(_message('refused', 'ca', label, 'missing_data',
                                                  f"CA '{label}' is missing refid or certificate data"))
                continue
            
            unreadable = stored_pem_refusal(crt)
            if unreadable:
                stats['cas_skipped'] += 1
                stats['messages'].append(_message('refused', 'ca', label, 'unreadable_certificate',
                                                  f"CA '{label}': {unreadable}", {'reason': unreadable}))
                continue

            # A certificate of a compromised key held here is taken only to be revoked
            try:
                left = attach_to_revoke(x509.load_pem_x509_certificate(base64.b64decode(crt)), 'import')
            except ImportConflict as e:
                stats['cas_skipped'] += 1
                if e.held is not None:
                    attached_refids[ca_refid] = e.held.refid
                    stats['messages'].append(_held_message(e.held, ca_data, label))
                else:
                    stats['messages'].append(_message('refused', 'ca', label, 'cross_certificate_refused',
                                                      f"CA '{label}': {e}", {'reason': str(e)}))
                continue
            if left:
                target, (row, notes) = left
                attached_cross.append((target, row))
                attached_refids[ca_refid] = target.refid
                stats['cas_cross_attached'] = stats.get('cas_cross_attached', 0) + 1
                reason = '. '.join(notes)
                if reason and not row.revoked:  # nothing is left to do for one its issuer has revoked already
                    stats['messages'].append(_message('note', 'ca', label, 'cross_compromised',
                                                      f"CA '{label}' attached to '{target.descr}': {reason}",
                                                      {'target': target.descr, 'reason': reason}))
                if _keep_attached_key(target, ca_data, label, stats):
                    keys_stored.append(target)
                continue

            # Before the refid match: a CA imported from the appliance and then renewed keeps its refid
            try:
                completed = _complete_pending_ca(ca_data, label, crt, username, deferreds)
            except _RowRefused as e:
                stats['cas_skipped'] += 1
                stats['messages'].append(_message('refused', 'ca', label, e.code, str(e), e.params))
                continue
            except _RowHeld as e:
                attached_refids[ca_refid] = e.ca.refid
                stats['cas_skipped'] += 1
                stats['messages'].append(_message('held', 'ca', label, 'held_meanwhile', str(e),
                                                  {'target': e.target}, _held_ca_ref(e.ca)))
                continue
            if completed is not None:
                pending, warnings, key_stored, deferred = completed
                attached_refids[ca_refid] = pending.refid
                completed_cas.append((pending, deferred.was_pending, deferred))
                stats['cas_completed'] += 1
                notes = [_message('note', 'ca', label, 'completion_warning',
                                  f"CA '{pending.descr}': {w}", {'target': pending.descr, 'reason': w})
                         for w in warnings]
                stats['messages'].extend(notes)
                # The very entries, not their text: a homonym's warning of the same text is another one
                parent_notes[pending.id] = [m for m, w in zip(notes, warnings)
                                            if w.startswith(parent_confirmation.PARENT_WARNINGS)]
                if key_stored:
                    keys_stored.append(pending)
                continue

            # Check if already exists by refid
            existing = CA.query.filter_by(refid=ca_refid).first()
            if existing:
                stats['cas_skipped'] += 1
                continue
            
            # A cross-certificate of a CA already held is attached to it, not stored as a second CA
            try:
                attached = cross_certs.attach_to_counterpart(crt, 'import')
            except cross_certs.CrossCertError as e:
                stats['cas_skipped'] += 1
                if e.holder is not None:
                    attached_refids[ca_refid] = e.holder.refid
                    stats['messages'].append(_held_message(e.holder, ca_data, label))
                else:
                    stats['messages'].append(_message('refused', 'ca', label, 'cross_certificate_refused',
                                                      f"CA '{label}': {e.message}", {'reason': e.message}))
                continue
            if attached:
                attached_cross.append(attached)
                attached_refids[ca_refid] = attached[0].refid
                stats['cas_cross_attached'] = stats.get('cas_cross_attached', 0) + 1
                if _keep_attached_key(attached[0], ca_data, label, stats):
                    keys_stored.append(attached[0])
                continue

            # After the cross attachment (a cross-certificate has its root's SKI): a CA held is not stored twice
            cert_info = _parse_cert(crt)
            held = _held_ca(cert_info, crt)
            if held is not None:
                attached_refids[ca_refid] = held.refid
                stats['cas_skipped'] += 1
                stats['messages'].append(_held_message(held, ca_data, label))
                continue

            # Check for duplicate by description (same CA, different refid from OPNsense)
            duplicate_by_name = CA.query.filter_by(
                descr=ca_data.get('descr'),
                imported_from='opnsense'
            ).first()
            
            if duplicate_by_name:
                # Skip duplicate - same CA already imported with different refid
                stats['cas_skipped'] += 1
                stats['messages'].append(_message(
                    'held', 'ca', label, 'same_name',
                    f"CA '{ca_data.get('descr')}' already exists with refid {duplicate_by_name.refid}",
                    {'refid': duplicate_by_name.refid}, _held_ca_ref(duplicate_by_name)))
                continue
            
            weak = weak_ca_key_refusal(_decoded_private_key(ca_data))
            if weak:
                stats['cas_skipped'] += 1
                stats['messages'].append(_message('refused', 'ca', label, 'weak_key',
                                                  f"CA '{label}' not imported: {weak}", {'reason': weak}))
                continue

            try:
                serial = int(ca_data.get('serial') or 0)
            except (TypeError, ValueError):
                serial = 0
             
            # Create CA
            ca = CA(
                refid=ca_refid,
                descr=_display_name(ca_data, 'Imported from OPNsense'),
                crt=crt,
                prv=_encoded_private_key(ca_data),
                serial=serial,
                subject=cert_info['subject'],
                issuer=cert_info['issuer'],
                serial_number=cert_info['serial_number'],
                ski=cert_info['ski'],
                valid_from=cert_info['valid_from'],
                valid_to=cert_info['valid_to'],
                imported_from='opnsense',
                created_by='import'
            )
            refused = new_ca_refusal(ca)
            if refused:
                stats['cas_skipped'] += 1
                stats['messages'].append(_message('refused', 'ca', label, 'compromised_key',
                                                  f"CA '{label}' not imported: {refused}", {'reason': refused}))
                continue

            db.session.add(ca)
            created_cas.append(ca)
            stats['cas_imported'] += 1

        # Linked once the whole batch exists, so a CA listed before its parent is chained too
        db.session.flush()
        from services.ca_service import CAService
        for ca in created_cas:
            ca.caref = _signing_parent(ca)
        # A completed CA reached before its parent's row (set order) is chained once the batch exists too
        relinked = [(ca, was_pending, deferred) for ca, was_pending, deferred in completed_cas if not ca.caref]
        proposed, void = [], set()
        for ca, _, deferred in relinked:
            ca.caref = _signing_parent(ca)
            notes = parent_notes.get(ca.id, [])
            void.update(id(notes[i]) for i in parent_confirmation.notes_voided_by_batch(
                ca, [m['text'] for m in notes], deferred, proposed))
        stats['messages'][:] = [m for m in stats['messages'] if id(m) not in void]
        # Revoked by its issuer before the import (record or served CRL): it arrives revoked (#343, #494)
        for ca in created_cas:
            CAService.apply_persisted_revocation(ca)
        # BR 1.1: a refusal (CabfRefused) refuses the whole import
        from services.cabf import activation as cabf_activation
        # Only a CA that was pending inherits the mode, as complete_external_ca has it
        cabf_activation.flow_down_linked(created_cas + [ca for ca, was_pending, _ in relinked if was_pending])
        # A completed CA left unlinked is named by its completion warning, unless the batch brought its proposal
        unverifiable_parents = parent_confirmation.notices([ca for ca in created_cas if not ca.caref] + proposed)

        for item_id in selected_ids:
            if item_id in all_certs:
                # Import Certificate
                cert_data = all_certs[item_id]
                cert_refid = _refid(cert_data)
                crt = _encoded_cert(cert_data)

                label = _display_name(cert_data, item_id)
                if not cert_refid or not crt:
                    stats['certs_skipped'] += 1
                    stats['messages'].append(_message('refused', 'certificate', label, 'missing_data',
                                                      f"Certificate '{label}' is missing refid or certificate data"))
                    continue
                
                unreadable = stored_pem_refusal(crt)
                if unreadable:
                    stats['certs_skipped'] += 1
                    stats['messages'].append(_message('refused', 'certificate', label, 'unreadable_certificate',
                                                      f"Certificate '{label}': {unreadable}", {'reason': unreadable}))
                    continue

                # Check if already exists by refid
                existing = Certificate.query.filter_by(refid=cert_refid).first()
                if existing:
                    stats['certs_skipped'] += 1
                    continue
                
                # Check for duplicate by description
                duplicate_by_name = Certificate.query.filter_by(
                    descr=cert_data.get('descr'),
                    imported_from='opnsense'
                ).first()
                
                if duplicate_by_name:
                    # Skip duplicate
                    stats['certs_skipped'] += 1
                    stats['messages'].append(_message(
                        'held', 'certificate', label, 'same_name',
                        f"Certificate '{cert_data.get('descr')}' already exists with refid {duplicate_by_name.refid}",
                        {'refid': duplicate_by_name.refid}, _held_certificate_ref(duplicate_by_name)))
                    continue
                
                cert_info = _parse_cert(crt)
                caref = cert_data.get('caref') or None
                caref = attached_refids.get(caref, caref)
                if caref:
                    caref = _entry_issuer_refid(CA.query.filter_by(refid=caref).first(), crt)
                # The very certificate already held (same DER): skipped without a word
                from services.smart_import.validator import find_existing_cert_by_identity
                if find_existing_cert_by_identity(Certificate, cert_info['serial_number'], cert_info['issuer'],
                                                  base64.b64decode(crt).decode('ascii', 'replace')):
                    stats['certs_skipped'] += 1
                    continue
                # uix_certificates_ca_serial: a config may hold the same certificate twice
                if Certificate.stored_under(caref, cert_info['serial_number']):
                    stats['certs_skipped'] += 1
                    stats['messages'].append(_message(
                        'refused', 'certificate', label, 'duplicate_serial',
                        f"Certificate '{label}': serial {cert_info['serial_number']} {Certificate.DUPLICATE_SERIAL}",
                        {'serial': cert_info['serial_number']}))
                    continue

                # Issued for a request pending here: that record holds it and keeps its key (#341)
                try:
                    request_row = _complete_pending_csr(cert_data, label, crt, caref, username)
                except ValueError as e:  # signed meanwhile by another request, which rolled the session back
                    db.session.rollback()
                    return error_response(f"Certificate '{label}': {e}", 409)
                if request_row is not None:
                    created_certs.append(request_row)
                    completed_csrs.append(request_row)
                    stats['certs_imported'] += 1
                    continue

                # Create certificate
                cert = Certificate(
                    refid=cert_refid,
                    descr=_display_name(cert_data, 'Imported from OPNsense'),
                    caref=caref,
                    crt=crt,
                    prv=_encoded_private_key(cert_data),
                    cert_type=cert_data.get('cert_type') or cert_data.get('type') or 'server_cert',
                    subject=cert_info['subject'],
                    issuer=cert_info['issuer'],
                    serial_number=cert_info['serial_number'],
                    aki=cert_info['aki'],
                    ski=cert_info['ski'],
                    valid_from=cert_info['valid_from'],
                    valid_to=cert_info['valid_to'],
                    san_dns=json.dumps(cert_info['san_dns']) if cert_info['san_dns'] else None,
                    san_ip=json.dumps(cert_info['san_ip']) if cert_info['san_ip'] else None,
                    san_email=json.dumps(cert_info['san_email']) if cert_info['san_email'] else None,
                    san_uri=json.dumps(cert_info['san_uri']) if cert_info['san_uri'] else None,
                    imported_from='opnsense',
                    created_by='import'
                )
                apply_persisted_revocation(cert)
                
                db.session.add(cert)
                created_certs.append(cert)
                stats['certs_imported'] += 1
        
        created_ca_ids = [ca.id for ca in created_cas]  # flushed above, read before the commit expires them
        # Commit all changes
        ok, _err = safe_commit(logger, "Failed to import OPNsense data", deadlock_retry=True)
        if not ok:
            return _err
        for deferred in deferreds:
            for entry in deferred.audits:
                AuditService.log_action(**entry, username=username, success=True)
            deferred.run_after_commit()
        for row in completed_csrs:
            AuditService.log_certificate(
                'certificate_imported', row, 'Certificate issued externally attached to its pending CSR '
                f'(private key {"kept" if row.prv else "absent"})', username=username)
        from auth.certificate_sessions import close_under_new_cas
        close_under_new_cas(created_ca_ids, username=g.current_user.username)
        for ca, row in attached_cross:
            cross_certs.announce(ca, 'attached', row, 'import')
        from services.webhook_service import emit_cert_imported
        for cert in created_certs:
            emit_cert_imported(cert.to_dict(), ca_refid=cert.caref, actor=g.current_user.username)
        for ca in keys_stored:
            AuditService.log_action(action='ca_key_imported', resource_type='ca', resource_id=ca.id,
                                    resource_name=ca.descr, details=f'Private key imported for CA: {ca.descr}',
                                    success=True)
        
        AuditService.log_action(
            action='opnsense_import',
            resource_type='import',
            resource_name=f'OPNsense ({host})',
            details=(f'Imported from OPNsense: {stats["cas_imported"]} CAs, {stats["cas_completed"]} pending CAs '
                     f'completed, {stats["certs_imported"]} certificates'),
            success=True
        )
        
        logger.info(f"OpnSense import complete: {stats['cas_imported']} CAs, {stats['cas_completed']} pending CAs "
                    f"completed, {stats['certs_imported']} certificates imported, "
                    f"{stats['cas_skipped'] + stats['certs_skipped']} skipped")
        
        return success_response(data={
            "imported": {
                "cas": stats['cas_imported'],
                "certificates": stats['certs_imported']
            },
            "cross_certificates_attached": stats.get('cas_cross_attached', 0),
            # CAs waiting here for their certificate that received it from the appliance (#504)
            "cas_completed": stats['cas_completed'],
            "skipped": stats['cas_skipped'] + stats['certs_skipped'],
            "errors": [m['text'] for m in stats['messages']],
            # The same messages typed: kind, type, row name, stable code and params, the record held (#504)
            "messages": stats['messages'],
            # CAs left without a parent whose signature cannot be checked here, with the one proposed
            "unverifiable_parents": unverifiable_parents,
        })
    
    except requests.exceptions.SSLError as e:
        # The fetch fails before anything joins the session; the rollback is
        # defensive, keeping this path symmetric with the generic handler.
        db.session.rollback()
        logger.error(f"OpnSense TLS certificate verification failed: {host}:{port}: {e}")
        return error_response(
            "SSL certificate verification failed. Enable 'Ignore SSL "
            "certificate (self-signed)' or install a certificate trusted "
            "by UCM on the OPNsense GUI.", 400)

    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with the FIPS or CA/Browser Forum problem type
    except ParentGone:
        db.session.rollback()
        return error_response(PARENT_GONE, 409)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):  # PostgreSQL chose this import as a deadlock's victim: nothing was kept
            logger.warning(f"OpnSense import failed: {e}")
            return error_response(DEADLOCK_RETRY, 409)
        logger.exception(f"OpnSense import failed: {str(e)}")
        return error_response("Import failed", 500)
