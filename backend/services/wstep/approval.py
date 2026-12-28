"""WSTEP requests held by a policy requiring approval (MS-WSTEP 3.1.4.2.1).

The client is answered with a pending RSTR carrying the approval request's
id as ``wstep:RequestID``, which it sends back with QueryTokenStatus; the
approval issues the certificate as the enrolment or renewal would have, under the
profile the request was held for, and only while it is enabled. Profile and CA are
replayed by name and refid: a restore on another installation does not remap the ids.
"""
import base64
import hashlib
import logging

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from models import CA, Certificate, db
from services import protocol_approval
from services.approval_evidence import DELETED_CERTIFICATE
from services.approval_names import same_names
from services.protocol_approval import ProtocolRequestGone
from utils.validity import stored_validity

logger = logging.getLogger(__name__)


def certificate_identity(cert) -> str:
    """The identity of a requester authenticated by its certificate."""
    return 'cert:' + hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest()


def _issued(csr, template, subject, san, signing_cert):
    """The names of the certificate the request is issued as; *subject*: the CSR's or the one UCM sets."""
    from services.wstep.wstep_service import _template_profile
    return protocol_approval.issued_names(
        csr, _template_profile(template, csr)[0], override_subject=None if subject == csr.subject else subject,
        override_san=san, renewal_of=signing_cert, san_template=template)


def make_gate(ca, *, operation, profile, identity=None, extra=None):
    """The gate ``wstep_service.issue`` and the renewals call before signing.
    A renewal's identity is the certificate it renews; the decision replays *profile*."""
    def gate(*, csr, template, subject, san, signing_cert=None, renewed=None, requester_sid=None):
        requester = certificate_identity(signing_cert) if signing_cert is not None else identity
        issued = _issued(csr, template, subject, san, signing_cert)
        data = dict(extra or {}, **issued.organization, requester_sid=requester_sid, operation=operation, profile_id=getattr(profile, 'id', None),
                    profile_name=getattr(profile, 'name', None), profile_realm=getattr(profile, 'realm', None))
        csr_ref = protocol_approval.csr_ref(csr)
        # A Kerberos renewal keeps the certificate it renews, which the approval supersedes
        renewal_of = signing_cert if signing_cert is not None else renewed
        if renewal_of is not None:
            data['renewal_of'] = renewal_of.public_bytes(Encoding.PEM).decode()
        return protocol_approval.gate_protocol_issuance(
            'wstep', ca=ca, template_id=getattr(template, 'id', None), cn=issued.cn, san_list=issued.dns,
            names=issued.shown,
            csr_pem=csr.public_bytes(Encoding.PEM).decode(), identity=requester,
            # By refid, which a restore keeps; the id form names requests held before it
            protocol_ref=protocol_approval.make_ref('wstep', operation, ca.refid, requester, csr_ref),
            former_refs=(protocol_approval.make_ref('wstep', operation, ca.id, requester, csr_ref),),
            renewal=operation == 'renew', extra=data, renewed=renewal_of, subject=issued.subject)
    return gate


NAMES_CHANGED = 'its names changed since the approval request'


def _names_as_approved(data):
    """The gate of an approved request: the names, the organization and the SID the directory gives now
    must be those it was held with. A request held before 3.13 did not record them all."""
    def gate(*, csr, template, subject, san, signing_cert=None, renewed=None, requester_sid=None):
        issued = _issued(csr, template, subject, san, signing_cert)
        now = {'names': same_names(issued.shown), 'requester_sid': requester_sid, **issued.organization}
        held = {k: same_names(data[k]) if k == 'names' else data[k] for k in now if k in data}
        if isinstance(data.get('names'), list) and any(now[k] != value for k, value in held.items()):
            raise protocol_approval.NamesChanged(NAMES_CHANGED)
    return gate


PROFILE_GONE = 'The Windows enrollment profile of the request no longer exists'


def _profile_gone(data):
    name = data.get('profile_name')
    return f'The Windows enrollment profile {name} no longer exists' if name else PROFILE_GONE


def _held_realm(data):
    """The realm the request was held for: its profile's, else its Kerberos principal's."""
    realm = data.get('profile_realm')
    if not realm and '@' in (data.get('kerberos_principal') or ''):
        realm = data['kerberos_principal'].rsplit('@', 1)[1]
    return (realm or '').upper() or None


def _held_profile(data):
    """The profile the request was held for, by name (by id when held before names were
    recorded), the default for one held before profiles were; None when it no longer exists.
    A name no longer found, or taken by a profile of another realm, falls back on the id when
    that profile has the request's realm (renamed)."""
    from models import WindowsEnrollmentProfile
    from services.windows_profiles import default_profile
    if data.get('profile_name'):
        profile = WindowsEnrollmentProfile.query.filter_by(name=data['profile_name']).one_or_none()
        realm, recorded_id = _held_realm(data), data.get('profile_id')
        # Another row under the name and another realm than the one recorded: a homonym
        if (profile is not None and recorded_id is not None and profile.id != int(recorded_id)
                and data.get('profile_realm') and (profile.realm or '').upper() != realm):
            profile = None
        if profile is None and recorded_id is not None and realm:
            renamed = db.session.get(WindowsEnrollmentProfile, int(recorded_id))
            if renamed is not None and (renamed.realm or '').upper() == realm:
                return renamed
        return profile
    if 'profile_id' not in data:
        return default_profile()
    profile_id = data['profile_id']
    return db.session.get(WindowsEnrollmentProfile, int(profile_id)) if profile_id is not None else None


def held_ca(data):
    """The CA the request was held on, by refid (by id when held before refids were recorded)."""
    if data.get('ca_refid'):
        return CA.query.filter_by(refid=data['ca_refid']).first()
    return db.session.get(CA, int(data['ca_id'])) if data.get('ca_id') is not None else None


def _issue(approval, data, gate=None):
    """Issue an approved request under the profile it was held for; refused at issuance
    when the CA or the profile is gone, or the profile no longer serves. *gate*: ``_names_as_approved``."""
    from services.wstep import wstep_service
    gate = gate or _names_as_approved(data)
    ca = held_ca(data)
    if ca is None:
        raise ProtocolRequestGone('The WSTEP CA no longer exists', refusal=protocol_approval.ISSUANCE_REFUSAL)
    profile = _held_profile(data)
    if profile is None:
        raise ProtocolRequestGone(_profile_gone(data), refusal=protocol_approval.ISSUANCE_REFUSAL)
    if not profile.enabled:
        raise ProtocolRequestGone(f'The Windows enrollment profile {profile.name} is disabled',
                                  refusal=protocol_approval.ISSUANCE_REFUSAL)
    validity_days = profile.validity_days
    validity_seconds = stored_validity(profile)
    csr = x509.load_pem_x509_csr(data['csr'].encode())
    require_pop = bool(data.get('require_pop', True))
    if data.get('operation') == 'renew':
        signing_cert = x509.load_pem_x509_certificate(data['renewal_of'].encode())
        db_cert, err = wstep_service.profile_renewable_certificate(ca, signing_cert, profile=profile)
        if not err:
            # The proof of possession was checked when the request came in
            cert_pem, err = wstep_service._sign_renewal(
                ca, signing_cert, db_cert, csr, validity_days, 'wstep', require_pop, gate,
                on_stored=protocol_approval.linker(approval), profile=profile,
                validity_seconds=validity_seconds)
    else:
        # The Kerberos renewal the request was held for: its certificate is checked again as on
        # arrival, so an expiry, a revocation or a renewal since withdraws it
        renewed = x509.load_pem_x509_certificate(data['renewal_of'].encode()) if data.get('renewal_of') else None
        cert_pem, err = wstep_service.issue(
            ca, csr.public_bytes(Encoding.DER), validity_days, require_pop=require_pop, gate=gate,
            kerberos_principal=data.get('kerberos_principal'), approved_renewal=renewed,
            on_stored=protocol_approval.linker(approval), profile=profile, validity_seconds=validity_seconds)
    if err:
        if isinstance(err, wstep_service.ServerError):
            raise ValueError(str(err))
        # The approver reads the audited form: the client is told the fixed refusal only
        raise ProtocolRequestGone(f'The WSTEP request can no longer be issued: {getattr(err, "audited", err)}',
                                  refusal=protocol_approval.ISSUANCE_REFUSAL)
    from services.windows_profiles import floor_audit_details
    cert = x509.load_pem_x509_certificate(cert_pem.encode())
    row = Certificate.query.filter_by(serial_number=str(cert.serial_number), caref=ca.refid).first()
    # Appended to the approval's entry, as the direct issuance's entry carries it
    return {'id': row.id if row is not None else None, 'cn': data.get('cn'), 'protocol': 'wstep',
            'serial_number': row.serial_number if row is not None else None,
            '_audit_details': floor_audit_details(cert, ca.refid)}


class _Asked(Exception):
    """The directory gave all the issuance reads of it."""


def _ask_directory(approval, data):
    """Go through the issuance up to its gate, for the directory's answers alone: nothing is signed nor stored."""
    def stop(**_names):
        raise _Asked
    try:
        _issue(approval, data, gate=stop)
    except _Asked:
        pass


def _gone(approval, data):
    if held_ca(data) is None:
        return 'The WSTEP CA no longer exists'
    return _profile_gone(data) if _held_profile(data) is None else None


protocol_approval.register('wstep_request', _issue, gone=_gone, ask=_ask_directory)


def request_for(request_id, ca, identity):
    """The request *request_id* names, when it is this requester's on this CA (None: any, the
    identity being the certificate itself); a pending one past its deadline is expired on the way."""
    from models.policy import ApprovalRequest
    if not str(request_id).isdecimal():
        return None
    approval = db.session.get(ApprovalRequest, int(request_id))
    if approval is None or approval.request_type != 'wstep_request':
        return None
    data = protocol_approval.request_data(approval)
    if data.get('identity') != identity or data.get(DELETED_CERTIFICATE):
        return None
    if ca is not None and getattr(held_ca(data), 'id', None) != ca.id:
        return None
    protocol_approval.expire_if_stale(approval)
    return approval


def issued_certificate(approval):
    """The certificate an approved request produced, None when none yet."""
    row = db.session.get(Certificate, approval.certificate_id) if approval.certificate_id else None
    if row is None or not row.crt:
        return None
    return x509.load_pem_x509_certificate(base64.b64decode(row.crt))
