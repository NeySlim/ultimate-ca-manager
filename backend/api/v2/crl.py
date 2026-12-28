"""
CRL & OCSP Routes v2.0
"""

from flask import Blueprint, request, g
from auth.unified import require_auth
from fips_mode import FipsRestricted
from utils.encryption import SecretUnreadable
from utils.response import success_response, error_response
from utils.db_transaction import safe_commit
from utils.protocol_url import get_protocol_base_url
from utils.trusted_proxy import client_ip
from models import db, CA, AuditLog
from models.crl import CRLMetadata
from services.crl_service import CRLService
from services.crl import CRLSigningKeyMismatch
from services.audit_service import AuditService
from services.cabf import CabfRefused, revocation as cabf_revocation
from datetime import timedelta
import logging

logger = logging.getLogger(__name__)

bp = Blueprint('crl_v2', __name__)

CRL_ALLOWED_DIGESTS = ('sha256', 'sha384', 'sha512')


def _next_publish(ca, crl):
    """Next scheduled publication (#207) — None when no cadence is configured."""
    interval = cabf_revocation.publish_interval_hours(ca) if ca else None
    if not interval or not crl:
        return None
    from utils.datetime_utils import utc_isoformat
    return utc_isoformat(crl.this_update + timedelta(hours=interval))


@bp.route('/api/v2/crl', methods=['GET'])
@require_auth(['read:crl'])
def list_crls():
    """List CRLs - returns latest base (full) CRL per CA"""
    from sqlalchemy import func
    
    # Get the latest base CRL for each CA (exclude delta CRLs)
    subquery = db.session.query(
        CRLMetadata.ca_id,
        func.max(CRLMetadata.crl_number).label('max_crl_number')
    ).filter(
        CRLMetadata.is_delta == False
    ).group_by(CRLMetadata.ca_id).subquery()
    
    crls = CRLMetadata.query.join(
        subquery,
        db.and_(
            CRLMetadata.ca_id == subquery.c.ca_id,
            CRLMetadata.crl_number == subquery.c.max_crl_number
        )
    ).all()
    
    # Batch-load delta CRLs to avoid N+1
    ca_ids = [crl.ca_id for crl in crls]
    delta_subq = db.session.query(
        CRLMetadata.ca_id,
        func.max(CRLMetadata.crl_number).label('max_num')
    ).filter(
        CRLMetadata.ca_id.in_(ca_ids),
        CRLMetadata.is_delta == True
    ).group_by(CRLMetadata.ca_id).subquery()
    
    deltas = CRLMetadata.query.join(delta_subq, db.and_(
        CRLMetadata.ca_id == delta_subq.c.ca_id,
        CRLMetadata.crl_number == delta_subq.c.max_num
    )).all() if ca_ids else []
    delta_map = {d.ca_id: d for d in deltas}
    
    # Read from the serials each CRL lists: a CRL in date can still miss a revocation
    from services.crl.content import cas_to_publish
    from services.crl.failures import signing_block
    behind = cas_to_publish()
    result = []
    for crl in crls:
        data = crl.to_dict()
        data['unlisted_revocations'] = behind.get(crl.ca_id, (0, None))[0]
        data['signing_block'] = signing_block(crl.ca) if crl.ca else None
        if crl.ca:
            data['caref'] = crl.ca.refid
            data['next_publish'] = _next_publish(crl.ca, crl)
        if crl.ca_id in delta_map:
            data['delta_crl'] = delta_map[crl.ca_id].to_dict()
        result.append(data)

    return success_response(data=result)


@bp.route('/api/v2/crl/<int:ca_id>', methods=['GET'])
@require_auth(['read:crl'])
def get_crl(ca_id):
    """Get CRL for CA"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
        
    crl = CRLMetadata.query.filter_by(ca_id=ca_id, is_delta=False).order_by(CRLMetadata.crl_number.desc()).first()
    if not crl:
        return success_response(data=None)
    
    data = crl.to_dict(include_crl_data=True)
    data['caref'] = ca.refid
    from services.crl.content import missing_from_served_crl
    from services.crl.failures import signing_block
    data['unlisted_revocations'] = len(missing_from_served_crl(ca))
    data['signing_block'] = signing_block(ca)
    data['next_publish'] = _next_publish(ca, crl)
    return success_response(data=data)


@bp.route('/api/v2/crl/<int:ca_id>/regenerate', methods=['POST'])
@require_auth(['write:crl'])
def regenerate_crl(ca_id):
    """Force CRL regeneration"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    
    # Check if CA has private key
    if not ca.has_private_key:
        return error_response(f'CA "{ca.descr}" does not have a private key - cannot sign CRL', 400)

    if not ca.crt:
        return error_response(f'CA "{ca.descr}" is awaiting its certificate - cannot generate CRL', 409)
        
    # Check offline status
    if ca.offline:
        return error_response(
            f"Cannot regenerate CRL: CA '{ca.descr}' is offline ({ca.offline_reason or 'no reason provided'})",
            400
        )
    
    try:
        crl_metadata = CRLService.generate_crl(ca.id, username=getattr(g, 'user', {}).get('username', 'admin') if hasattr(g, 'user') else 'admin')
        
        AuditService.log_action(
            action='crl_regenerate',
            resource_type='crl',
            resource_id=str(ca_id),
            resource_name=ca.descr,
            details=f'Regenerated CRL for CA: {ca.descr}',
            success=True
        )
        
        data = crl_metadata.to_dict() if crl_metadata else None
        if data:
            data['caref'] = ca.refid
        
        try:
            from websocket.emitters import on_crl_regenerated
            on_crl_regenerated(ca_id, ca.descr, data.get('next_update', '') if data else '', data.get('entries_count', 0) if data else 0)
        except Exception:
            pass
        
        return success_response(
            data=data,
            message='CRL regenerated successfully'
        )
    except FipsRestricted as e:
        _audit_not_signed(ca_id, e)
        raise  # the app handler answers 400 with the FIPS problem type
    except CRLSigningKeyMismatch as e:
        _audit_not_signed(ca_id, e)
        return error_response(str(e), 409)
    except SecretUnreadable as e:
        # The message names the secret, never its value: the operator knows what to restore
        logger.error(f'Failed to regenerate CRL: {e}')
        _audit_not_signed(ca_id, e)
        return error_response(str(e), 500)
    except Exception as e:
        logger.error(f'Failed to regenerate CRL: {e}')
        return error_response(_audit_not_signed(ca_id, e), 500)


def _audit_not_signed(ca_id, exc, what='CRL'):
    """The failure audited with its cause; returns the message for the caller, without the
    exception's text (an OS error carries server paths)."""
    from services.crl.failures import failure_cause
    from services.revocation_publication import crl_failure_message
    db.session.rollback()
    ca = db.session.get(CA, ca_id)
    message = crl_failure_message(ca)
    AuditService.log_ca('crl_generation_failed', ca,
                        f'{what} of {ca.descr} not signed ({failure_cause(ca, exc)}): {message}', success=False)
    return message


@bp.route('/api/v2/crl/<int:ca_id>/auto-regen', methods=['POST'])
@require_auth(['write:crl'])
def toggle_auto_regen(ca_id):
    """Enable/disable automatic CRL regeneration for a CA"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    
    data = request.get_json() or {}
    enabled = data.get('enabled', not ca.cdp_enabled)  # Toggle if not specified
    from services.cabf import revocation as cabf_revocation
    refusal = cabf_revocation.cdp_off_refusal(ca, enabled)
    if refusal:
        return error_response(refusal, 409)

    try:
        ca.cdp_enabled = enabled
        if not enabled:
            # Written, then judged on the mode as a concurrent activation committed it (BR 4.9.7)
            db.session.flush()
            db.session.refresh(ca, ['cabf_mode'])
            refusal = cabf_revocation.cdp_off_refusal(ca, enabled)
            if refusal:
                db.session.rollback()
                return error_response(refusal, 409)
        
        # Auto-generate CDP URL if enabling and no URLs configured
        primary_cdp = ca.get_primary_cdp_url()
        if enabled and (not primary_cdp or primary_cdp.startswith('https://')):
            base_url = get_protocol_base_url()
            if not base_url:
                return error_response('Cannot auto-generate CDP URL: configure a FQDN or Protocol Base URL in Settings first', 400)
            ca.set_cdp_urls([f"{base_url}/cdp/{ca.url_ref}.crl"])
        
        # Audit log
        username = getattr(g, 'user', {}).get('username', 'admin') if hasattr(g, 'user') else 'admin'
        from services.audit.staging import stage_audit_entry
        stage_audit_entry(
            action='crl_auto_regen_toggle',
            resource_type='ca',
            resource_id=str(ca.id),
            resource_name=ca.descr,
            username=username,
            details=f"{'Enabled' if enabled else 'Disabled'} automatic CRL regeneration",
            ip_address=client_ip(),
            success=True,
        )
        ok, err = safe_commit(logger, 'Failed to update CRL settings')
        if not ok:
            return err

        return success_response(
            data=ca.to_dict(),
            message=f"Automatic CRL regeneration {'enabled' if enabled else 'disabled'}"
        )
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to update CRL auto-regen setting: {e}')
        return error_response("Failed to update CRL settings", 500)


@bp.route('/api/v2/crl/<int:ca_id>/delta', methods=['GET'])
@require_auth(['read:crl'])
def get_delta_crl(ca_id):
    """Get latest delta CRL for a CA"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    
    delta = CRLService.get_latest_delta_crl(ca_id)
    if not delta:
        return success_response(data=None)
    
    data = delta.to_dict(include_crl_data=True)
    data['caref'] = ca.refid
    return success_response(data=data)


@bp.route('/api/v2/crl/<int:ca_id>/delta/regenerate', methods=['POST'])
@require_auth(['write:crl'])
def regenerate_delta_crl(ca_id):
    """Force delta CRL generation"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    if not ca.has_private_key:
        return error_response('CA does not have a private key', 400)
    if not ca.cdp_enabled:
        return error_response('CDP is not enabled for this CA', 400)
    if not ca.delta_crl_enabled:
        return error_response('Delta CRL is not enabled for this CA', 400)
    if cabf_revocation.in_mode(ca):
        raise CabfRefused(cabf_revocation.crl_setting_violations(ca, None, None, True))

    try:
        username = getattr(g, 'user', {}).get('username', 'admin') if hasattr(g, 'user') else 'admin'
        crl_metadata = CRLService.generate_delta_crl(ca.id, username=username)
        
        data = crl_metadata.to_dict() if crl_metadata else None
        if data:
            data['caref'] = ca.refid
        
        return success_response(data=data, message='Delta CRL generated successfully')
    except CRLSigningKeyMismatch as e:
        return error_response(str(e), 409)
    except ValueError as e:
        logger.warning(f'Delta CRL generation rejected for CA {ca_id}: {e}')
        msg = str(e)
        if 'not found' in msg:
            return error_response('CA not found', 404)
        elif 'private key' in msg:
            return error_response('CA does not have a private key', 400)
        elif 'base CRL' in msg:
            return error_response('No base CRL exists: generate a full CRL first', 400)
        return error_response('Delta CRL generation failed', 400)
    except Exception as e:
        logger.error(f'Failed to generate delta CRL: {e}')
        _audit_not_signed(ca_id, e, 'Delta CRL')
        return error_response("Failed to generate delta CRL", 500)


@bp.route('/api/v2/crl/<int:ca_id>/config', methods=['GET'])
@require_auth(['read:crl'])
def get_crl_config(ca_id):
    """Full CRL schedule config for a CA (#207)"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    latest = CRLMetadata.query.filter_by(ca_id=ca_id, is_delta=False).order_by(
        CRLMetadata.crl_number.desc()
    ).first()
    return success_response(data={
        'crl_validity_days': ca.crl_validity_days or 7,
        'crl_publish_interval_hours': ca.crl_publish_interval_hours,
        'crl_digest': ca.effective_crl_digest(),
        'next_publish': _next_publish(ca, latest),
    })


@bp.route('/api/v2/crl/<int:ca_id>/config', methods=['POST'])
@require_auth(['write:crl'])
def configure_crl(ca_id):
    """Configure full CRL schedule for a CA (#207).

    Validity and publish cadence are decoupled: publishing more often than the
    validity window gives relying parties a grace period, so the interval must
    stay at or below the validity.
    """
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    data = request.get_json() or {}

    try:
        if 'validity_days' in data:
            validity = int(data['validity_days'])
            # Cap raised to 5 years for offline root CAs (#236): an offline
            # root may be unable or unwilling to re-sign CRLs yearly. Online
            # CAs should stay well below 365.
            if validity < 1 or validity > 1825:
                return error_response('validity_days must be between 1 and 1825', 400)
            ca.crl_validity_days = validity

        if 'publish_interval_hours' in data:
            if data['publish_interval_hours'] in (None, '', 0):
                ca.crl_publish_interval_hours = None
            else:
                interval = int(data['publish_interval_hours'])
                if interval < 1 or interval > 8760:
                    return error_response(
                        'publish_interval_hours must be between 1 and 8760', 400)
                ca.crl_publish_interval_hours = interval

        if 'digest' in data:
            digest = str(data['digest'] or '').lower().strip()
            if ca.effective_crl_digest() is None:
                # A key that fixes its own hash (ML-DSA, EdDSA) takes no digest, empty clears one
                if digest:
                    db.session.rollback()
                    return error_response(
                        f'{ca.key_type} signs without a separate digest: leave the CRL digest empty', 400)
                ca.crl_digest = None
            elif digest not in CRL_ALLOWED_DIGESTS:
                return error_response(
                    f"digest must be one of {', '.join(CRL_ALLOWED_DIGESTS)}", 400)
            else:
                ca.crl_digest = digest

        # R1, R2 of a CA in CA/Browser Forum mode (BR 4.9.7, 7.2)
        refused = cabf_revocation.crl_setting_violations(
            ca, ca.crl_validity_days, ca.crl_publish_interval_hours, False)
        if refused:
            db.session.rollback()
            raise CabfRefused(refused)

        effective_validity = ca.crl_validity_days or 7
        if (ca.crl_publish_interval_hours
                and ca.crl_publish_interval_hours > effective_validity * 24):
            db.session.rollback()
            return error_response(
                'publish_interval_hours cannot exceed the CRL validity '
                f'({effective_validity} days): the validity margin is the grace period',
                400)

        ok, err = safe_commit(logger, 'Failed to update CRL schedule')
        if not ok:
            return err

        # Recorded after the schedule is saved. Written first, this call was
        # the one that decided: it commits the session it is given and rolls
        # all of it back when its own entry cannot be written, so an audit
        # failure undid the schedule while the commit that followed committed
        # nothing, reported success, and the answer carried the values that
        # had just been lost.
        AuditService.log_action(
            action='crl_config',
            resource_type='ca',
            resource_id=str(ca.id),
            resource_name=ca.descr,
            details=(
                f"CRL schedule: validity={ca.crl_validity_days or 7}d, "
                f"publish={ca.crl_publish_interval_hours}h, "
                f"digest={ca.effective_crl_digest() or 'none (the key signs without one)'}"
            ),
            success=True
        )

        latest = CRLMetadata.query.filter_by(ca_id=ca_id, is_delta=False).order_by(
            CRLMetadata.crl_number.desc()
        ).first()
        return success_response(
            data={
                'crl_validity_days': ca.crl_validity_days or 7,
                'crl_publish_interval_hours': ca.crl_publish_interval_hours,
                'crl_digest': ca.effective_crl_digest(),
                'next_publish': _next_publish(ca, latest),
            },
            message='CRL schedule updated'
        )
    except CabfRefused:
        raise  # the app handler answers 400 with the requirements
    except (ValueError, TypeError):
        db.session.rollback()
        return error_response('Invalid CRL schedule values', 400)
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to configure CRL schedule: {e}')
        return error_response('Failed to update CRL schedule', 500)


@bp.route('/api/v2/crl/<int:ca_id>/delta-config', methods=['POST'])
@require_auth(['write:crl'])
def configure_delta_crl(ca_id):
    """Configure delta CRL settings for a CA"""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    
    data = request.get_json() or {}
    
    if data.get('enabled') and cabf_revocation.in_mode(ca):
        raise CabfRefused(cabf_revocation.crl_setting_violations(ca, None, None, True))
    try:
        if 'enabled' in data:
            ca.delta_crl_enabled = bool(data['enabled'])
        if 'interval' in data:
            interval = int(data['interval'])
            if interval < 1 or interval > 168:  # 1h to 7 days
                return error_response('Interval must be between 1 and 168 hours', 400)
            ca.delta_crl_interval = interval
        
        username = getattr(g, 'user', {}).get('username', 'admin') if hasattr(g, 'user') else 'admin'
        ok, err = safe_commit(logger, 'Failed to update delta CRL settings')
        if not ok:
            return err

        # After the commit, for the reason written in configure_crl above.
        AuditService.log_action(
            action='delta_crl_config',
            resource_type='ca',
            resource_id=str(ca.id),
            resource_name=ca.descr,
            details=f"Delta CRL config: enabled={ca.delta_crl_enabled}, interval={ca.delta_crl_interval}h",
            success=True
        )

        return success_response(
            data={
                'delta_crl_enabled': ca.delta_crl_enabled,
                'delta_crl_interval': ca.delta_crl_interval
            },
            message='Delta CRL configuration updated'
        )
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to configure delta CRL: {e}')
        return error_response("Failed to update delta CRL settings", 500)


@bp.route('/api/v2/ocsp/status', methods=['GET'])
@require_auth(['read:certificates'])
def get_ocsp_status():
    """Get OCSP service status"""
    try:
        ocsp_cas = CA.query.filter_by(ocsp_enabled=True).count()
        enabled = ocsp_cas > 0
        return success_response(data={
            'enabled': enabled,
            'running': enabled,
            'ca_count': ocsp_cas
        })
    except Exception as e:
        logger.warning(f"OCSP status check failed: {e}")
        return success_response(data={
            'enabled': False,
            'running': False,
            'ca_count': 0
        })


@bp.route('/api/v2/ocsp/stats', methods=['GET'])
@require_auth(['read:certificates'])
def get_ocsp_stats():
    """OCSP requests answered since the service started, and how many came from the cache"""
    from api.ocsp_routes import request_stats
    from models.ocsp import OCSPResponse
    stats = request_stats()
    try:
        cached = OCSPResponse.query.count()
    except Exception as e:
        logger.error(f"OCSP stats query failed: {e}")
        cached = 0
    return success_response(data={
        'total_requests': stats['requests'],
        'cache_hits': stats['cache_hits'],
        'cached_responses': cached,
    })
