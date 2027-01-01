"""What forbids deleting a resource, written once for both delete paths.

Every deletable resource is reachable through two routes: `DELETE /<id>` and
`POST /bulk/delete`. They answer differently -- one an HTTP status, the other
a per-item entry in a `failed` list -- but the *question* they ask is the same:
may this row go? Asking it twice is how the two drifted. A template bound to a
SCEP profile was refused by the unit route and deleted by the bulk one, which
left the profile pointing at an id SQLite hands to the next template created.

So the question lives here and the answer is rendered by the caller. A blocker
carries both wordings because the two routes have always phrased them
differently and their clients read those strings; single-sourcing the *set* of
blockers is the point, not re-wording the messages.

The functions are generators: a caller that only needs the first blocker does
not pay for the queries behind the others, which is what the unit routes did
when they checked conditions one at a time.
"""

from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

from models import CA, Certificate, db
from models.policy import CertificatePolicy
from utils.datetime_utils import utc_now
from utils.revocation_reasons import HOLD_REASONS

# Bulk id lists are capped so one request cannot turn into an unbounded number
# of per-item transactions and audit entries. 100 is the cap the CA bulk routes
# have always published; the other bulk routes had none at all.
MAX_BULK_IDS = 100
# An export only reads: one file holds what the lists export at most (EXPORT_MAX of the interface)
MAX_EXPORT_IDS = 10_000


@dataclass(frozen=True)
class DeletionBlocker:
    """One reason a row may not be deleted.

    `status` and `message` are what the unit route answers with; `brief` is the
    shorter phrasing the bulk routes put in their per-item `failed` entries.
    """

    status: int
    message: str
    brief: str
    # The bindings in the way, by name for a caller who reads their kind (#490), and their number
    names: Tuple[str, ...] = ()
    count: int = 0


def first_blocker(blockers: Iterator[DeletionBlocker]) -> Optional[DeletionBlocker]:
    """The first blocker, or None when the row may go."""
    return next(iter(blockers), None)


def parse_bulk_ids(data, most=MAX_BULK_IDS):
    """Validate the `{ids: [...]}` body shared by every bulk route, of *most* ids.

    Returns `(ids, None)` or `(None, flask_response)`. The messages are the
    ones the CA bulk routes already returned -- the other routes accepted
    anything truthy, so a JSON string was iterated character by character and
    an id list of any length became that many transactions.
    """
    from utils.response import error_response

    if not data or not data.get('ids'):
        return None, error_response('ids array required', 400)
    ids = data['ids']
    if not isinstance(ids, list):
        return None, error_response('ids must be an array', 400)
    if len(ids) > most:
        return None, error_response(
            f'Too many ids (max {most} per request)', 400)
    return ids, None


def _may_read(permission) -> bool:
    """Whether the caller may read bindings of a kind: always outside a request (a service)."""
    from flask import g, has_request_context
    if not has_request_context():
        return True
    from auth.unified import has_permission
    return has_permission(permission, getattr(g, 'permissions', None) or [])


def _named(names, permission) -> tuple:
    return tuple(names) if _may_read(permission) else ()


def _ca_label(ca) -> str:
    """A CA as the caller may see it: its name when it reads the CA, else its number."""
    from auth import ca_scope
    from flask import has_request_context
    if not has_request_context() or ca_scope.covers(ca_scope.scope_of('read:cas'), ca.id):
        return ca.descr or ca.common_name or f'CA #{ca.id}'
    return f'CA #{ca.id}'


def _publishing_twins(ca, deleted_refids) -> list:
    """The records of ``ca``'s subject and key not deleted with it that publish revocations of
    that key: they sign for it, or UCM serves an external CRL of theirs."""
    from services.cert.local_revocation import _external_crl_cas, _signs_for
    from utils.cert_issuer import same_key_refids
    refids = [r for r in same_key_refids(ca) if r != ca.refid and r not in deleted_refids]
    if not refids:
        return []
    external = set(_external_crl_cas(ca))
    return [twin for twin in CA.query.filter(CA.refid.in_(refids)).order_by(CA.id)
            if _signs_for(twin) or twin.id in external]


def _descends_from(ca, ancestor) -> bool:
    """Whether ``ancestor`` is above ``ca`` through ``caref`` (a loop of carefs ends the walk)."""
    seen, refid = set(), ca.caref
    while refid and refid not in seen:
        if refid == ancestor.refid:
            return True
        seen.add(refid)
        refid = db.session.query(CA.caref).filter(CA.refid == refid).scalar()
    return False


def _common_ancestor(ca, twin):
    """The nearest CA above both ``ca`` and ``twin`` through ``caref``, or None."""
    seen, refid = set(), ca.caref
    while refid and refid not in seen:
        seen.add(refid)
        ancestor = CA.query.filter_by(refid=refid).first()
        if ancestor is None:
            return None
        if _descends_from(twin, ancestor):
            return ancestor
        refid = ancestor.caref
    return None


def _twin_exit(ca, twin, shown) -> str:
    """The way out of a twin's hold that exists: one tree deletion taking both, deleting the twin
    first, or none when each publishes the revocations of the other."""
    from models.revoked_serial import RevokedSerial
    from services.cert.local_revocation import _external_crl_cas, _signs_for
    if _descends_from(twin, ca):
        return 'Delete this CA with what it issued: that record goes with it.'
    if _descends_from(ca, twin):
        return f'Delete {shown} with what it issued: this CA goes with it.'
    twin_issued = twin.refid and (Certificate.query.filter_by(caref=twin.refid).first() is not None
                                  or RevokedSerial.query.filter_by(caref=twin.refid).first() is not None)
    if twin_issued and (_signs_for(ca) or ca.id in set(_external_crl_cas(ca))):
        # Twins that hold each other still go together with the tree of a CA above both
        ancestor = _common_ancestor(ca, twin)
        if ancestor is not None:
            return f'Delete {_ca_label(ancestor)} with what it issued: both go with it.'
        return ('This CA publishes the revocations of what that record issued too: neither can be '
                'deleted while the other remains, so both stay.')
    return 'Delete that record first.'


def ca_deletion_blockers(ca, tree=False, tree_refids=()) -> Iterator[DeletionBlocker]:
    """Why this certificate authority may not be deleted.

    ``tree``: its sub-CAs and the certificates it issued go with it (#490), so they do not block;
    ``tree_refids``: the CAs deleted with it, whose same-key records do not hold it either.
    """
    child_cas = 0 if tree else CA.query.filter_by(caref=ca.refid).count()
    if child_cas > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: {child_cas} intermediate CA(s) depend on it. '
            'Delete them first.',
            f'{child_cas} intermediate CA(s) depend on it',
        )

    issued_certs = 0 if tree else Certificate.query.filter_by(caref=ca.refid).count()
    if issued_certs > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: {issued_certs} certificate(s) were issued by '
            'it. Revoke and delete them first.',
            f'{issued_certs} certificate(s) issued by it',
        )
    if tree:
        yield from _signing_profile_blockers(
            Certificate.caref == ca.refid, 'Cannot delete a certificate this CA issued')
    # Bindings that name the authority by foreign key: PostgreSQL refuses the
    # delete outright, SQLite would leave them pointing at nothing.
    from models.scep import ScepProfile
    scep_names = sorted(n for (n,) in db.session.query(ScepProfile.name).filter_by(ca_refid=ca.refid))
    scep_profiles = len(scep_names)
    if scep_profiles > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: {scep_profiles} SCEP profile(s) issue from it. '
            'Rebind or delete them first.',
            f'{scep_profiles} SCEP profile(s) issue from it',
            _named(scep_names, 'read:scep'), scep_profiles,
        )
    from models import WindowsEnrollmentProfile as Profile
    windows_names = sorted(n for (n,) in db.session.query(Profile.name).filter(
        db.or_(Profile.issuing_ca_refid == ca.refid, Profile.policy_ca_refid == ca.refid)))
    windows_profiles = len(windows_names)
    if windows_profiles > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: {windows_profiles} Windows enrollment profile(s) use it. '
            'Point them at another CA first.',
            f'{windows_profiles} Windows enrollment profile(s) use it',
            _named(windows_names, 'read:xcep'), windows_profiles,
        )
    from models.acme_models import AcmeDomain, AcmeLocalDomain
    acme_names = sorted(
        [d for (d,) in db.session.query(AcmeDomain.domain).filter_by(issuing_ca_id=ca.id)]
        + [d for (d,) in db.session.query(AcmeLocalDomain.domain).filter_by(issuing_ca_id=ca.id)])
    acme_domains = len(acme_names)
    if acme_domains > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: {acme_domains} ACME domain(s) issue from it. '
            'Point them at another CA first.',
            f'{acme_domains} ACME domain(s) issue from it',
            _named(acme_names, 'read:acme'), acme_domains,
        )
    from models.policy import CertificatePolicy
    policy_names = sorted(n for (n,) in db.session.query(CertificatePolicy.name).filter_by(ca_id=ca.id))
    policies = len(policy_names)
    if policies > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: {policies} issuance policy(ies) are scoped to it. '
            'Rescope or delete them first.',
            f'{policies} issuance policy(ies) scoped to it',
            _named(policy_names, 'read:policies'), policies,
        )
    yield from _ca_setting_blockers(ca)
    # A same-key record that stays lists this CA's revocations on its CRL (RFC 5280 §3.3): they
    # must not leave it before the certificates expire, nor certificates go without revocation
    from models.revoked_serial import RevokedSerial
    if ca.refid and (Certificate.query.filter_by(caref=ca.refid).first() is not None
                     or RevokedSerial.query.filter_by(caref=ca.refid).first() is not None):
        for twin in _publishing_twins(ca, set(tree_refids)):
            shown = _ca_label(twin)
            yield DeletionBlocker(
                409,
                f'Cannot delete CA: {shown} has the same subject and key and publishes the '
                f'revocations of what this CA issued. {_twin_exit(ca, twin, shown)}',
                f'Same-key CA {shown} publishes its revocations',
            )
    from models.deploy import CRLDeployBinding
    crl_bindings = CRLDeployBinding.query.filter_by(ca_id=ca.id).count()
    if crl_bindings > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete CA: its CRL is deployed to {crl_bindings} target(s). '
            'Remove the CRL deployment binding(s) first.',
            f'CRL deployed to {crl_bindings} target(s)',
        )


# What each setting naming a CA is called, and where it is changed
CA_SETTING_WORDING = {
    'scep_ca_id': ('the default SCEP CA', 'the SCEP settings'),
    'acme.issuing_ca_id': ('the default ACME issuing CA', 'the ACME settings'),
    'acme.device.issuing_ca_refid': ('the issuing CA of ACME device certificates', 'the Devices tab of the ACME page'),
    'est_ca_refid': ('the default EST CA', 'the EST settings'),
    'tsa_ca_refid': ('the timestamping (TSA) CA', 'the Timestamping settings'),
    'mtls_trusted_ca_id': ('the trusted CA of mTLS client certificates', 'Settings > Security, under mTLS Authentication'),
}


def setting_names_ca(value, ca, by_number=True) -> bool:
    """A setting value names this CA: its refid, or (number settings) what the readers' int() takes."""
    value = (value or '').strip()
    return bool(value) and (value == ca.refid or (by_number and _int_or_none(value) == ca.id))


def _int_or_none(value):
    """The number the readers' int() takes from a setting ('05' and ' +5' are 5), or None."""
    from services.settings_registry import stored_id
    return stored_id(value)


def _ca_setting_blockers(ca) -> Iterator[DeletionBlocker]:
    """Global settings whose value names this CA, as the backup manifest declares them.

    A number would pass to the next CA SQLite gives it (#426) and a refid would
    dangle: the setting is changed first, never emptied behind the administrator.
    """
    import json
    import re
    from models.system_config import SystemConfig
    from services.backup.manifest import CA_REFID_SETTINGS, SETTING_REFERENCES

    declared = [(r, True) for r in SETTING_REFERENCES]
    declared += [(r, False) for r in CA_REFID_SETTINGS]
    declared = [(r, by_number) for r, by_number in declared if r.value == 'certificate_authorities']
    # The declared settings have fixed keys (a test holds it): read those rows, not the table
    fixed = {re.sub(r'\\(.)', r'\1', reference.pattern) for reference, _ in declared}
    for row in SystemConfig.query.filter(SystemConfig.key.in_(fixed)).order_by(SystemConfig.key):
        value = (row.value or '').strip()
        for reference, by_number in declared:
            if setting_names_ca(value, ca, by_number) and re.fullmatch(reference.pattern, row.key):
                label, screen = CA_SETTING_WORDING.get(row.key, (f'named by the setting {row.key}', 'Settings'))
                yield DeletionBlocker(
                    409,
                    f'Cannot delete CA: it is {label}. Clear it or choose another one in {screen} first.',
                    label[4:] if label.startswith('the ') else label,
                )
    # est_labels maps each EST label to the refid of the CA it reaches
    labels = SystemConfig.query.filter_by(key='est_labels').first()
    try:
        mapping = json.loads(labels.value) if labels and labels.value else {}
    except ValueError:
        mapping = {}
    names = sorted(k for k, v in mapping.items() if v == ca.refid) if isinstance(mapping, dict) else []
    if names:
        # A label is named only to a caller who reads the EST settings
        said = ', '.join(names) if _may_read('read:est') else str(len(names))
        yield DeletionBlocker(
            409,
            f"Cannot delete CA: EST label(s) {said} route to it. "
            'Remove them or point them at another CA in the EST settings first.',
            f"EST label(s) {said} route to it",
            _named(names, 'read:est'), len(names),
        )


def _signing_profile_blockers(which, refusal) -> Iterator[DeletionBlocker]:
    """The code signing profiles (#537) that name a certificate matching *which*."""
    from models.code_signing import CodeSigningProfile
    names = sorted(n for (n,) in db.session.query(CodeSigningProfile.name).join(
        Certificate, Certificate.refid == CodeSigningProfile.certificate_refid).filter(which))
    if names:
        shown = f' ({", ".join(names)})' if _may_read('read:code_signing') else ''
        yield DeletionBlocker(
            409,
            f'{refusal}: a code signing profile signs with it{shown}. '
            'Give the profile another certificate or delete it first.',
            f'A code signing profile signs with it{shown}',
            _named(names, 'read:code_signing'), len(names),
        )


def certificate_deletion_blockers(cert, memo=None) -> Iterator[DeletionBlocker]:
    """Why this certificate may not be deleted.

    A valid certificate whose revocation would reach relying parties (its CA
    publishes in UCM, or its Microsoft or ACME CA is told) is revoked first;
    only one no revocation can reach goes without (issue #450). ``memo`` is
    ``issuer_publishes``'s, kept across a bulk deletion.
    """
    from services.cert.issued_lookup import row_revoked
    from services.cert.local_revocation import answered_without_record, issuer_publishes
    # Revoked by its row or by its serial's record, as the Revoke action reads it
    if cert.crt and not row_revoked(cert) and issuer_publishes(cert, memo):
        if not cert.valid_to or cert.valid_to >= utc_now():
            yield DeletionBlocker(
                409,
                'Cannot delete a valid certificate: revoke it first so the '
                'CRL and OCSP responder reflect the change.',
                'Cannot delete a valid certificate: revoke it first',
            )
    yield from _signing_profile_blockers(
        Certificate.refid == cert.refid, 'Cannot delete this certificate')
    # RFC 9608 leaves its revocation off any CRL: while valid, the row is what OCSP answers from
    if cert.crt and (not cert.valid_to or cert.valid_to >= utc_now()) and answered_without_record(cert, memo):
        yield DeletionBlocker(
            409,
            'Cannot delete this revoked certificate while it is valid: it carries noRevAvail, so no '
            'CRL lists its revocation, but the OCSP responder answers revoked if asked.',
            'Revoked noRevAvail certificate: the OCSP responder answers from it until it expires',
        )


def template_deletion_blockers(template) -> Iterator[DeletionBlocker]:
    """Why this certificate template may not be deleted.

    SCEP profiles and ACME profiles keep only the numeric id, with no foreign
    key: a binding left behind silently applies whichever template is created
    under that id next.
    """
    if template.is_system:
        yield DeletionBlocker(
            403, 'Cannot delete system templates', 'Cannot delete system template')
        return

    template_id = template.id

    cert_count = Certificate.query.filter_by(template_id=template_id).count()
    if cert_count > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete: template is used by {cert_count} certificate(s)',
            f'In use by {cert_count} certificate(s)',
        )

    policy_count = CertificatePolicy.query.filter_by(template_id=template_id).count()
    if policy_count > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete: template is used by {policy_count} policy/policies',
            f'In use by {policy_count} policy/policies',
        )

    from models.scep import ScepProfile
    scep_count = ScepProfile.query.filter_by(template_id=template_id).count()
    if scep_count > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete: template is bound to {scep_count} SCEP '
            'profile(s); unbind it first',
            f'Bound to {scep_count} SCEP profile(s)',
        )

    from models import WindowsProfileTemplate
    windows_count = WindowsProfileTemplate.query.filter_by(template_id=template_id).count()
    if windows_count > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete: template is offered by {windows_count} Windows enrollment '
            'profile(s); remove it from them first',
            f'Offered by {windows_count} Windows enrollment profile(s)',
        )

    from services.acme import profiles as acme_profiles
    bound_profiles = acme_profiles.profiles_bound_to_template(template_id)
    if bound_profiles:
        joined = ', '.join(bound_profiles)
        yield DeletionBlocker(
            409,
            'Cannot delete: template is bound to ACME profile(s) ' + joined,
            'Bound to ACME profile(s) ' + joined,
        )


def intune_app_deletion_blockers(app) -> Iterator[DeletionBlocker]:
    """Why this Intune app registration may not be deleted."""
    from models.scep import ScepProfile
    names = sorted(p.name for p in ScepProfile.query.filter_by(intune_app_id=app.id))
    if names:
        yield DeletionBlocker(
            409,
            f"Cannot delete: the app registration is used by {len(names)} SCEP "
            f"profile(s): {', '.join(names)}. Point them at another one first.",
            f'Used by {len(names)} SCEP profile(s)',
        )


def numbered_ca_settings(ca_id) -> list:
    """The stored settings keyed by this CA's number, as the backup manifest declares them."""
    from models import SystemConfig
    from services.backup.restore.setting_refs import reference_of

    keys = []
    for (key,) in SystemConfig.query.with_entities(SystemConfig.key):
        found = reference_of(key)
        if found and found[0].key == 'certificate_authorities' and found[1].group(1) == str(ca_id):
            keys.append(key)
    return keys


def purge_ca_dependents(ca) -> str:
    """Stage the rows that must not outlive a CA, and say what was staged.

    Deleting these was the unit route's job and the bulk route never learned
    it. `revoked_serials` is the one that matters: the rows deliberately
    outlive the certificate they describe, so an authority with no
    certificates left can still own them, and they carry a real foreign key
    to `certificate_authorities.refid`. Left behind they either refuse the
    delete outright on PostgreSQL or, on SQLite where foreign keys are not
    enforced, keep being emitted into CRLs for an authority that is gone.
    """
    from models.crl import CRLMetadata
    from models.ocsp import OCSPResponse
    from models.revoked_serial import RevokedSerial
    from models.scep import SCEPRequest

    from models.ca_cross_certificate import CACrossCertificate

    from models.est_signer_cert import EstSignerCert
    CACrossCertificate.query.filter_by(ca_id=ca.id).delete()
    EstSignerCert.query.filter_by(ca_id=ca.id).delete()
    crl_count = CRLMetadata.query.filter_by(ca_id=ca.id).delete()
    ocsp_count = OCSPResponse.query.filter_by(ca_id=ca.id).delete()
    rs_count = RevokedSerial.query.filter_by(caref=ca.refid).delete()
    # The enrolment history of the authority: same foreign key, same fate.
    scep_count = SCEPRequest.query.filter_by(ca_refid=ca.refid).delete()
    # Settings named after its number would pass to the next CA given that number
    from models import SystemConfig
    SystemConfig.query.filter(SystemConfig.key.in_(numbered_ca_settings(ca.id))).delete(
        synchronize_session=False)

    if crl_count or ocsp_count or rs_count or scep_count:
        return (f"Deleted {crl_count} CRL(s), {ocsp_count} OCSP response(s), "
                f"{rs_count} revoked serial(s) and {scep_count} SCEP request(s)")
    return ''


def acme_account_deletion_blockers(acct, deactivate=False) -> Iterator[DeletionBlocker]:
    """Why this ACME CA account may not be deleted, or deactivated: issued orders it renews,
    or the ACME proxy set to use it (#524).

    Deactivation acts at the CA on ``account_url``, so it also counts what reaches the
    account through another row holding it."""
    from sqlalchemy import false, or_
    from models.acme_client_account import AcmeClientAccount
    from models.acme_models import AcmeClientOrder
    from services.acme.acme_client_service import AcmeClientService
    from services.acme.acme_proxy_account import chosen_account_id

    verb = 'deactivate' if deactivate else 'delete'
    same_account = {acct.id: acct.label}
    if deactivate and acct.account_url:
        same_account |= {row.id: row.label for row in AcmeClientAccount.query.filter_by(account_url=acct.account_url)}
    names = AcmeClientOrder.account_url == acct.account_url if acct.account_url else false()
    candidates = AcmeClientOrder.query.filter(
        AcmeClientOrder.status == 'issued',
        AcmeClientOrder.renewal_enabled == True,  # noqa: E712
        or_(AcmeClientOrder.acme_client_account_id.in_(list(same_account)), names),
    ).order_by(AcmeClientOrder.id).all()
    # The account each order renews under, resolved as the renewal resolves it
    domains = [o.primary_domain or f'order {o.id}' for o in candidates
               if getattr(AcmeClientService.order_account(o), 'id', None) in same_account]
    if domains:
        shown = ', '.join(domains[:5]) + (f' and {len(domains) - 5} more' if len(domains) > 5 else '')
        yield DeletionBlocker(
            409,
            f'Cannot {verb} the ACME account: {len(domains)} issued order(s) renew through it '
            f'({shown}). Turn off their automatic renewal in the order list, or delete them, first.',
            f'{len(domains)} issued order(s) renew through it',
        )
    chosen = chosen_account_id()
    if chosen in same_account:
        used = 'the ACME proxy uses it'
        if chosen != acct.id:
            used = f'the ACME proxy uses the same account at the CA, through "{same_account[chosen]}"'
        yield DeletionBlocker(
            409,
            f'Cannot {verb} the ACME account: {used}. Choose another upstream CA account, '
            'or none, in Public certificates > ACME Proxy first.',
            used,
        )


def connector_deletion_blockers(connector) -> Iterator[DeletionBlocker]:
    """Why this Active Directory connector may not be deleted."""
    from models import WindowsEnrollmentProfile
    profiles = WindowsEnrollmentProfile.query.filter_by(connector_id=connector.id).count()
    if profiles > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete the connector: {profiles} Windows enrollment profile(s) use it. '
            'Point them at another connector first.',
            f'{profiles} Windows enrollment profile(s) use it',
        )


def windows_profile_deletion_blockers(profile) -> Iterator[DeletionBlocker]:
    """Why this Windows enrollment profile may not be deleted."""
    from models import WindowsEnrollmentProfile
    # The last profile goes even as the default, so that Windows enrollment can be withdrawn (#511)
    if profile.is_default and WindowsEnrollmentProfile.query.filter(
            WindowsEnrollmentProfile.id != profile.id).first() is not None:
        yield DeletionBlocker(
            409,
            'Cannot delete the default profile while other profiles remain: delete them first, '
            'or disable it instead.',
            'it is the default profile',
        )
    now = utc_now()
    # A held certificate may be released (RFC 5280 5.3.1), so it counts as valid
    valid = Certificate.query.filter(
        Certificate.windows_profile_id == profile.id,
        db.or_(Certificate.revoked.is_(None), Certificate.revoked.is_(False),
               Certificate.revoke_reason.in_(HOLD_REASONS)),
        db.or_(Certificate.valid_to.is_(None), Certificate.valid_to > now),
    ).count()
    if valid > 0:
        yield DeletionBlocker(
            409,
            f'Cannot delete the profile: {valid} valid certificate(s) were issued through it. '
            'Disable it instead, or revoke them first.',
            f'{valid} valid certificate(s) were issued through it',
        )
