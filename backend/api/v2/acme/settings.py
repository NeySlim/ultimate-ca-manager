"""ACME settings and stats routes"""
import json
from flask import g, request
from models import db, AcmeOrder, SystemConfig, CA, Certificate
from services.audit_service import AuditService
from services.cert_service import CertificateService
from auth.unified import require_auth
from utils.cert_status import current_condition
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from utils.request_fields import (
    BOOL, CHECKED, OBJECT, Body, Field, accepts, nullable, text)
from utils.row_id import row_id
from utils.signing_ca import signing_ca_problem
from utils.acme_public_url import get_acme_public_base, get_acme_public_host
from services.acme import AcmeService, profiles as acme_profiles
from services.protocol_activity import protocol_activity

from . import bp, logger
from .accounts import account_key_types
from services.acme import dns_persist as acme_dns_persist
from services.acme.terms import terms_of_service


def _supersedable_orders():
    """The orders that issued, newest first; a device may hold several certificates at once, so a
    newer one of the same device replaces none."""
    orders = AcmeOrder.query.filter(
        AcmeOrder.certificate_id.isnot(None),
        AcmeOrder.status == 'valid'
    ).order_by(AcmeOrder.created_at.desc()).all()
    return [o for o in orders if o.device_identifier is None]


def _count_superseded_certificates():
    """Count old Local ACME server certificates that have been replaced by renewals.
    For each unique set of identifiers, only the latest order's certificate is current."""
    orders = _supersedable_orders()

    if not orders:
        return 0

    # For each unique identifiers set, keep only the latest cert_id
    current_cert_ids = set()
    seen_identifiers = set()
    all_cert_ids = set()
    for order in orders:
        all_cert_ids.add(order.certificate_id)
        ident_key = order.identifiers  # JSON string, same domains = same key
        if ident_key not in seen_identifiers:
            seen_identifiers.add(ident_key)
            current_cert_ids.add(order.certificate_id)

    superseded_ids = all_cert_ids - current_cert_ids
    if not superseded_ids:
        return 0

    return Certificate.query.filter(
        Certificate.id.in_(superseded_ids),
        Certificate.revoked == False
    ).count()


def _revoke_superseded_certificates(user):
    """``(revoked, held)``: the superseded certificates of the local ACME server revoked for *user*, and those
    left because a policy submits their revocation to approval, as a renewal leaves them (``renewal_choice``)."""
    from services.approval_gate import renewal_choice
    orders = _supersedable_orders()

    if not orders:
        return 0, 0

    current_cert_ids = set()
    seen_identifiers = set()
    all_cert_ids = set()
    for order in orders:
        all_cert_ids.add(order.certificate_id)
        ident_key = order.identifiers
        if ident_key not in seen_identifiers:
            seen_identifiers.add(ident_key)
            current_cert_ids.add(order.certificate_id)

    superseded_ids = all_cert_ids - current_cert_ids
    if not superseded_ids:
        return 0, 0

    from services.cert.issued_lookup import row_revoked
    # Revoked by its row or by its CA's record of its serial: left as it is
    superseded = [cert for cert in Certificate.query.filter(
        Certificate.id.in_(superseded_ids),
        Certificate.revoked == False
    ).all() if not row_revoked(cert)]

    revoked_count = held_count = 0
    for cert in superseded:
        try:
            if renewal_choice(user, cert)[1] is not None:
                held_count += 1
                continue
            CertificateService.revoke_certificate(
                cert_id=cert.id, reason='superseded', username='system', revoke_related=False
            )
            revoked_count += 1
        except Exception as e:
            logger.warning(f"Failed to revoke superseded cert {cert.id}: {e}")

    return revoked_count, held_count


@bp.route('/api/v2/acme/settings', methods=['GET'])
@require_auth(['read:acme'])
def get_acme_settings():
    """Get ACME configuration"""
    # Get settings from SystemConfig
    ca_id_cfg = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()

    # Read forgivingly, like the dashboard tile: a stored `yes` or `on`
    # is an enabled server, and only an explicit off turns it off.
    from services.settings_registry import effective, stored_id
    enabled = effective('acme.enabled')
    ca_id = ca_id_cfg.value if ca_id_cfg else None

    # Revoke on renewal setting
    revoke_on_renewal_cfg = SystemConfig.query.filter_by(key='acme.revoke_on_renewal').first()
    revoke_on_renewal = revoke_on_renewal_cfg.value == 'true' if revoke_on_renewal_cfg else False
    superseded_count = _count_superseded_certificates()

    # CAA checking (RFC 8659/8657)
    caa_enforce_cfg = SystemConfig.query.filter_by(key='acme_caa_enforce').first()
    caa_enforce = bool(caa_enforce_cfg and caa_enforce_cfg.value == 'true')
    caa_ident_cfg = SystemConfig.query.filter_by(key='acme_caa_identifiers').first()
    caa_identifiers = caa_ident_cfg.value if caa_ident_cfg else ''
    private_cfg = SystemConfig.query.filter_by(key='acme.allow_private_ips').first()
    allow_private_ips = private_cfg is None or str(private_cfg.value).strip().lower() in ('1', 'true', 'yes', 'on')

    # Get CA name if CA ID is set
    ca_name = None
    if ca_id:
        ca = CA.query.filter_by(refid=ca_id).first()
        if not ca:
            ca = db.session.get(CA, stored_id(ca_id)) if stored_id(ca_id) else None
        if ca:
            ca_name = ca.common_name
        signing_ca = None if signing_ca_problem(ca) else ca
    else:
        signing_ca = AcmeService()._select_signing_ca(None, warn=False)

    return success_response(data={
        'enabled': enabled,
        'issuing_ca_id': ca_id,
        'issuing_ca_name': ca_name,
        # The CA orders are signed by today; None: the chosen one cannot sign, or no CA can
        'signing_ca': signing_ca and {'id': signing_ca.id, 'name': signing_ca.descr or signing_ca.common_name},
        'provider': 'Built-in ACME Server',
        'contact_email': 'admin@ucm.local',
        'acme_public_base_url': get_acme_public_base(request),
        'revoke_on_renewal': revoke_on_renewal,
        'superseded_count': superseded_count,
        'caa_enforce': caa_enforce,
        'caa_identifiers': caa_identifiers,
        # HTTP-01 / TLS-ALPN-01 towards RFC 1918, loopback and link-local targets
        'allow_private_ips': allow_private_ips,
        'terms_of_service': terms_of_service(),
        # ACME Profiles Extension (draft-ietf-acme-profiles). Returned
        # normalised (defaults filled in) so the UI shows what clients get.
        'profiles': acme_profiles.get_profiles(),
        # Fallback signing digest for orders without a profile (#303)
        'default_digest': acme_profiles.get_default_digest(),
        # Key types an account created by hand can have
        'account_key_types': account_key_types(),
        # Profile for orders that name none; '' keeps the historical defaults
        'default_profile': acme_profiles.get_default_profile(),
        # dns-persist-01 (draft-ietf-acme-dns-persist) — opt-in persistent
        # TXT validation, issuer domains derive from the CAA identifiers
        # (or the public ACME hostname when unset)
        'dns_persist_enabled': acme_dns_persist.is_enabled(),
        'dns_persist_issuer_domains': acme_dns_persist.get_issuer_domain_names(
            fallback_host=get_acme_public_host(request)),
    })


_TERMS_BODY = Body({'title': nullable(text()), 'body': nullable(text())})


@bp.route('/api/v2/acme/settings', methods=['PATCH'])
@require_auth(['write:acme'])
@accepts(Body({
    **{key: BOOL for key in ('enabled', 'revoke_on_renewal', 'revoke_superseded', 'caa_enforce',
                             'allow_private_ips', 'dns_persist_enabled')},
    'issuing_ca_id': nullable(Field('the id or the refid of a CA',
                                    lambda v: isinstance(v, str) or row_id(v) is not None)),
    'caa_identifiers': nullable(text()), 'terms_of_service': nullable(OBJECT),
    'default_digest': CHECKED, 'default_profile': CHECKED, 'profiles': CHECKED,
    # Documented before 3.14, never applied: a policy holds the orders, not this route
    'require_approval': Field('false: a policy decides which orders wait for approval', lambda v: v is False),
}, read_only=(
    'validity_days', 'issuing_ca_name', 'signing_ca', 'provider', 'contact_email', 'acme_public_base_url',
    'superseded_count', 'dns_persist_issuer_domains', 'revoked_count', 'account_key_types')))
def update_acme_settings():
    """Update ACME configuration"""
    data = request.json
    refused = _TERMS_BODY.refuse(data.get('terms_of_service') or {}, prefix='terms_of_service.')
    if refused:
        return refused

    # Update enabled status
    if 'enabled' in data:
        enabled_cfg = SystemConfig.query.filter_by(key='acme.enabled').first()
        if not enabled_cfg:
            enabled_cfg = SystemConfig(key='acme.enabled', description='ACME server enabled')
            db.session.add(enabled_cfg)
        enabled_cfg.value = 'true' if data['enabled'] else 'false'

    # Update issuing CA
    if 'issuing_ca_id' in data:
        ca_id_cfg = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
        if not ca_id_cfg:
            ca_id_cfg = SystemConfig(key='acme.issuing_ca_id', description='ACME issuing CA refid')
            db.session.add(ca_id_cfg)
        if data['issuing_ca_id']:
            # The CA must be able to sign now, not fail every order later
            from models import CA
            from utils.signing_ca import signing_ca_problem
            chosen = CA.query.filter_by(refid=str(data['issuing_ca_id'])).first()
            if chosen is None and str(data['issuing_ca_id']).isdigit():
                chosen = db.session.get(CA, int(data['issuing_ca_id']))
            problem = signing_ca_problem(chosen)
            if problem and str(data['issuing_ca_id']) != (ca_id_cfg.value or ''):
                return error_response(problem, 400)
        # Stored as text whatever the client sends: the page sends a number (#493)
        ca_id_cfg.value = str(data['issuing_ca_id']) if data['issuing_ca_id'] else ''

    # Update revoke on renewal
    if 'revoke_on_renewal' in data:
        revoke_cfg = SystemConfig.query.filter_by(key='acme.revoke_on_renewal').first()
        if not revoke_cfg:
            revoke_cfg = SystemConfig(key='acme.revoke_on_renewal', description='Revoke old certificate after ACME renewal')
            db.session.add(revoke_cfg)
        revoke_cfg.value = 'true' if data['revoke_on_renewal'] else 'false'

    # CAA checking: enforce = fail-closed on DNS lookup errors (default is
    # soft-fail for air-gapped deployments); identifiers = comma-separated
    # issuer domains matched against CAA issue/issuewild records
    if 'caa_enforce' in data:
        caa_cfg = SystemConfig.query.filter_by(key='acme_caa_enforce').first()
        if not caa_cfg:
            caa_cfg = SystemConfig(key='acme_caa_enforce',
                                   description='Fail ACME issuance on CAA DNS lookup errors')
            db.session.add(caa_cfg)
        caa_cfg.value = 'true' if data['caa_enforce'] else 'false'

    if 'allow_private_ips' in data:
        private_cfg = SystemConfig.query.filter_by(key='acme.allow_private_ips').first()
        if not private_cfg:
            private_cfg = SystemConfig(key='acme.allow_private_ips',
                                       description='HTTP-01/TLS-ALPN-01 may target private addresses')
            db.session.add(private_cfg)
        private_cfg.value = 'true' if data['allow_private_ips'] else 'false'

    if 'caa_identifiers' in data:
        ident_cfg = SystemConfig.query.filter_by(key='acme_caa_identifiers').first()
        if not ident_cfg:
            ident_cfg = SystemConfig(key='acme_caa_identifiers',
                                     description='CAA issuer domains (comma-separated)')
            db.session.add(ident_cfg)
        ident_cfg.value = str(data['caa_identifiers'] or '').strip()[:1000]

    # dns-persist-01 (draft-ietf-acme-dns-persist) — opt-in persistent
    # validation: long-lived issuance capability bound to account key (draft
    # §7.2), hence the explicit toggle with UI warning rather than a default.
    if 'dns_persist_enabled' in data:
        persist_cfg = SystemConfig.query.filter_by(key=acme_dns_persist.CONFIG_ENABLED_KEY).first()
        if not persist_cfg:
            persist_cfg = SystemConfig(
                key=acme_dns_persist.CONFIG_ENABLED_KEY,
                description='Offer dns-persist-01 challenge (persistent TXT validation)')
            db.session.add(persist_cfg)
        persist_cfg.value = 'true' if data['dns_persist_enabled'] else 'false'

    # Update Terms of Service
    if 'terms_of_service' in data:
        tos_cfg = SystemConfig.query.filter_by(key='acme.terms_of_service').first()
        if not tos_cfg:
            tos_cfg = SystemConfig(key='acme.terms_of_service', description='ACME Terms of Service (title + body, JSON)')
            db.session.add(tos_cfg)
        tos_value = data['terms_of_service']
        if tos_value and (tos_value.get('title') or tos_value.get('body')):
            tos_cfg.value = json.dumps({
                'title': (tos_value.get('title') or '').strip()[:200],
                'body': (tos_value.get('body') or '').strip()[:10000],
            })
        else:
            tos_cfg.value = json.dumps({'title': '', 'body': ''})

    # Fallback signing digest for no-profile orders (#303)
    if 'default_digest' in data:
        digest = data.get('default_digest')
        if not isinstance(digest, str) or digest.lower() not in ('sha256', 'sha384', 'sha512'):
            return error_response('default_digest must be sha256, sha384 or sha512', 400)
        digest_cfg = SystemConfig.query.filter_by(
            key=acme_profiles.DEFAULT_DIGEST_KEY).first()
        if not digest_cfg:
            digest_cfg = SystemConfig(
                key=acme_profiles.DEFAULT_DIGEST_KEY,
                description='Default ACME signing digest for orders without a profile',
            )
            db.session.add(digest_cfg)
        digest_cfg.value = digest.lower()

    # Profile for orders that name none, checked against the profiles this
    # request saves when it saves any (#378)
    if 'default_profile' in data:
        default_profile = data.get('default_profile') or ''
        known = (data.get('profiles') or {}) if 'profiles' in data else acme_profiles.get_profiles()
        if not isinstance(default_profile, str) or (
                default_profile and (not isinstance(known, dict) or default_profile not in known)):
            return error_response('default_profile must name a configured profile', 400)
        profile_cfg = SystemConfig.query.filter_by(
            key=acme_profiles.DEFAULT_PROFILE_KEY).first()
        if not profile_cfg:
            profile_cfg = SystemConfig(
                key=acme_profiles.DEFAULT_PROFILE_KEY,
                description='ACME profile applied to orders that name none',
            )
            db.session.add(profile_cfg)
        profile_cfg.value = default_profile

    # Update certificate profiles (draft-ietf-acme-profiles)
    if 'profiles' in data:
        profiles_value = data['profiles'] or {}
        valid, err = acme_profiles.validate_config(profiles_value)
        if not valid:
            return error_response(f'Invalid profiles: {err}', 400)
        from services.acme.devices import config as device_config
        in_use = device_config.load().profile
        if in_use and in_use not in profiles_value:
            return error_response(f"The ACME profile '{in_use}' issues the certificates of attested devices: "
                                  'choose another one in the Devices tab first', 409)
        profiles_value = acme_profiles.normalize_validity(profiles_value)
        profiles_cfg = SystemConfig.query.filter_by(
            key=acme_profiles.CONFIG_KEY).first()
        if not profiles_cfg:
            profiles_cfg = SystemConfig(
                key=acme_profiles.CONFIG_KEY,
                description='ACME certificate profiles (draft-ietf-acme-profiles)',
            )
            db.session.add(profiles_cfg)
        profiles_cfg.value = json.dumps(profiles_value)
        if 'default_profile' not in data:
            # A default left naming a removed profile would come back to life
            # with any later profile of that name
            stale = SystemConfig.query.filter_by(key=acme_profiles.DEFAULT_PROFILE_KEY).first()
            if stale and stale.value and stale.value not in profiles_value:
                stale.value = ''

    # BR 6.3.2: under a CA in CA/Browser Forum mode, a profile beyond the maximum is not saved
    db.session.flush()
    from services.cabf.profile import acme_cas_that_may_sign, configured_validity_refusal
    issuing = acme_cas_that_may_sign()
    for name, spec in acme_profiles.get_profiles().items():
        refusal = configured_validity_refusal(issuing, spec.get('validity_seconds'), f'the ACME profile {name}')
        if refusal:
            db.session.rollback()
            return error_response(refusal, 400)

    ok, _err = safe_commit(logger, "Failed to update ACME settings")
    if not ok:
        return _err

    # Revoke existing superseded certs if requested
    revoked_count = held_count = 0
    if data.get('revoke_on_renewal') and data.get('revoke_superseded'):
        revoked_count, held_count = _revoke_superseded_certificates(getattr(g, 'current_user', None))

    AuditService.log_action(
        action='acme_settings_update',
        resource_type='acme',
        resource_name='ACME Settings',
        details='Updated ACME server settings'
                + (f', revoked {revoked_count} superseded cert(s)' if revoked_count else '')
                + (f', {held_count} left valid: their revocation needs approval' if held_count else ''),
        success=True
    )

    return success_response(
        data={**data, 'revoked_count': revoked_count, 'held_count': held_count},
        message='ACME settings updated'
    )


@bp.route('/api/v2/acme/stats', methods=['GET'])
@require_auth(['read:acme'])
def get_acme_stats():
    """Orders by state, what each view of the ACME page lists, and the last operation"""
    from models import AcmeOrder as _AcmeOrder, AcmeAccount as _AcmeAccount
    from models.acme_models import AcmeEabCredential, AcmeLocalDomain
    from models.acme_device import AcmeDevice
    total_orders = _AcmeOrder.query.count()
    pending_orders = _AcmeOrder.query.filter_by(status='pending').count()
    valid_orders = _AcmeOrder.query.filter_by(status='valid').count()
    invalid_orders = _AcmeOrder.query.filter_by(status='invalid').count()
    active_accounts = _AcmeAccount.query.filter_by(status='valid').count()

    return success_response(data={
        'total_orders': total_orders,
        'pending_orders': pending_orders,
        'valid_orders': valid_orders,
        'invalid_orders': invalid_orders,
        'active_accounts': active_accounts,
        'total_accounts': _AcmeAccount.query.count(),
        'local_domains': AcmeLocalDomain.query.count(),
        'eab_credentials': AcmeEabCredential.query.count(),
        'devices': AcmeDevice.query.count(),
        'issued_certificates': Certificate.query.filter(Certificate.source == 'acme', current_condition()).count(),
        **protocol_activity('acme'),
    })
