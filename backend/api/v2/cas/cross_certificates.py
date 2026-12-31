"""Cross-certificates of a CA (#400): /api/v2/cas/<id>/cross-certificates."""
import logging
from datetime import datetime, timedelta

from cryptography.hazmat.primitives import serialization
from flask import Response, g, request

from auth import ca_scope
from auth.unified import has_permission, require_auth
from models import CA, db
from models.ca_cross_certificate import CACrossCertificate
from services.approval_names import comment_error
from services.audit_service import AuditService
from services import approval_gate
from services.ca import ca_approval, cross_certs
from services.ca.chain_usage import chain_usage
from services.ca.cross_certs import CrossCertError
from utils.response import created_response, error_response, no_content_response, success_response
from utils.sanitize import content_disposition

from . import bp

logger = logging.getLogger(__name__)


def _username():
    return getattr(getattr(g, 'current_user', None), 'username', None) or 'system'


def _ca_and_row(ca_id, xid=None, readable=False):
    """``readable``: a read route, where a CA outside the caller's ``read:cas`` scope is not found (#464)."""
    ca = db.session.get(CA, ca_id)
    if not ca or (readable and not ca_scope.covers(ca_scope.scope_of('read:cas'), ca.id)):
        return None, None, error_response('CA not found', 404)
    if xid is None:
        return ca, None, None
    row = db.session.get(CACrossCertificate, xid)
    if not row or row.ca_id != ca.id:
        return ca, None, error_response('Cross-certificate not found', 404)
    return ca, row, None


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def list_cross_certificates(ca_id):
    ca, _, err = _ca_and_row(ca_id, readable=True)
    if err:
        return err
    with cross_certs.without_storing():
        return success_response(data=[{**row.to_dict(), 'issuer_held': cross_certs.issuer_of(row) is not None}
                                      for row in cross_certs.list_for(ca)])


@bp.route('/api/v2/cas/<int:ca_id>/chain-variants', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def chain_variants_of_ca(ca_id):
    """The chains this CA can present on export (``default`` is what a plain export returns): ``primary`` and one per cross-certificate on its path.
    ``chain_gap``: what the chain exported with that variant lacks, null when complete."""
    from api.v2.cas.export import gap_of
    from utils.ca_chain import chain_variants
    ca, _, err = _ca_and_row(ca_id, readable=True)
    if err:
        return err
    variants = chain_variants(ca, substitute_start=False)
    return success_response(data=[
        {**v, 'chain_gap': gap_of(ca, 'auto' if v['default'] else v['id'])} for v in variants])


@bp.route('/api/v2/cas/<int:ca_id>/chain-usage', methods=['GET'])
@require_auth(['read:cas', 'read:certificates'], ca_scoped=True)
def chain_usage_of_ca(ca_id):
    """Certificates and deploy bindings that still chain to this CA; bindings are only named with ``read:deploy``."""
    ca, _, err = _ca_and_row(ca_id, readable=True)
    if err:
        return err
    if not ca_scope.covers(ca_scope.scope_of('read:certificates'), ca.id):
        return error_response(ca_scope.NOT_IN_SCOPE, 403)
    # Counted over what the caller reads: its certificates and its CAs (#464)
    certificates, cas = ca_scope.scope_of('read:certificates'), ca_scope.scope_of('read:cas')
    return success_response(data=chain_usage(
        ca, with_targets=has_permission('read:deploy', g.permissions),
        certificates=None if certificates is ca_scope.ALL else ca_scope.certificate_filter('read:certificates'),
        cas=None if cas is ca_scope.ALL else cas))


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates', methods=['POST'])
@require_auth(['write:cas'])
def attach_cross_certificate(ca_id):
    """Body (JSON): ``{certificate: PEM, served?: bool}``. Not served unless asked."""
    ca, _, err = _ca_and_row(ca_id)
    if err:
        return err
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response('JSON body must be an object', 400)
    served = data.get('served', False)
    if not isinstance(served, bool):
        return error_response('served must be true or false', 400)
    try:
        cert = cross_certs.parse_certificate(data.get('certificate') or data.get('pem') or '')
        row, warnings = cross_certs.attach_certificate(ca, cert, _username(), served=served)
    except CrossCertError as e:
        db.session.rollback()
        return error_response(e.message, e.status, details=e.details, problem_type=e.problem_type)
    cross_certs.announce(ca, 'attached', row, _username())
    return created_response({**row.to_dict(), 'warnings': warnings}, 'Cross-certificate attached')


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def get_cross_certificate(ca_id, xid):
    _, row, err = _ca_and_row(ca_id, xid, readable=True)
    if err:
        return err
    return success_response(data=row.to_dict())


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>', methods=['PATCH'])
@require_auth(['write:cas'])
def update_cross_certificate(ca_id, xid):
    """Body (JSON): ``{served: bool}``. At most one cross-certificate per CA is served."""
    ca, row, err = _ca_and_row(ca_id, xid)
    if err:
        return err
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('served'), bool):
        return error_response('served must be true or false', 400)
    try:
        cross_certs.set_served(ca, row, data['served'])
    except CrossCertError as e:
        db.session.rollback()
        return error_response(e.message, e.status, details=e.details, problem_type=e.problem_type)
    cross_certs.announce(ca, 'served' if row.served else 'unserved', row, _username())
    return success_response(data=row.to_dict())


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>', methods=['DELETE'])
@require_auth(['write:cas'])
def detach_cross_certificate(ca_id, xid):
    ca, row, err = _ca_and_row(ca_id, xid)
    if err:
        return err
    snapshot = row.to_dict()
    cross_certs.detach(row)
    AuditService.log_ca('ca_cross_certificate_detached', ca,
                        f'Cross-certificate detached from CA {ca.descr}: {snapshot["subject"]} by {snapshot["issuer"]}',
                        username=_username())
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca.to_dict(), actor=_username(),
                    changes={'cross_certificate': 'detached', 'cross_certificate_id': snapshot['id']})
    return no_content_response()


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>/revoke', methods=['POST'])
@require_auth(['write:cas'])
def revoke_cross_certificate(ca_id, xid):
    """Revoke the cross-certificate at its issuer; the CA it certifies is not revoked."""
    from utils.datetime_utils import to_naive_utc
    from utils.revocation_reasons import invalid_reason_message, normalize_revocation_reason
    ca, row, err = _ca_and_row(ca_id, xid)
    if err:
        return err
    # A malformed body must not become an "unspecified" revocation
    data = request.get_json(silent=True)
    if data is None:
        if request.get_data(cache=True).strip():
            return error_response('Invalid JSON body', 400)
        data = {}
    if not isinstance(data, dict):
        return error_response('JSON body must be an object', 400)
    refused = comment_error(data)
    if refused:
        return error_response(refused, 400)
    reason = normalize_revocation_reason(data.get('reason', 'unspecified'))
    if reason is None:
        return error_response(invalid_reason_message(data.get('reason')), 400)
    invalidity_at = None
    if data.get('invalidity_date'):
        try:
            raw = str(data['invalidity_date']).strip().replace('Z', '+00:00')
            invalidity_at = to_naive_utc(datetime.fromisoformat(raw))
        except (ValueError, TypeError, OverflowError) as e:
            return error_response(f'Invalid invalidity_date: {e}', 400)
        from utils.datetime_utils import utc_now
        if invalidity_at > utc_now() + timedelta(minutes=5):
            return error_response('invalidity_date cannot be in the future', 400)
    if reason in ('certificateHold', 'certificate_hold'):
        return error_response('A cross-certificate cannot be put on hold: revocation is permanent', 400)
    if row.revoked and data.get('reason'):
        return _give_reason(ca, row, reason, data)
    if not row.revoked:
        issuer = cross_certs.issuer_of(row)
        if issuer is not None:
            from services.cabf.revocation import refuse_reason
            refuse_reason(issuer, reason, ca_certificate=True)  # the app handler answers 400 with the requirements
        # A serial the issuer already publishes needs no approval: only the row is brought in line
        if issuer is not None and not cross_certs.published_record(row, issuer):
            try:
                from services.approval_gate import approval_payload, queue_cross_revocation
                policy, approval = queue_cross_revocation(
                    g.current_user, row, issuer, reason=reason, invalidity_at=invalidity_at,
                    comment=data.get('approval_comment'))
            except Exception as e:
                logger.error(f"Policy evaluation failed for cross-certificate {xid}: {e}", exc_info=True)
                return error_response('Policy evaluation failed; the cross-certificate was not revoked', 500)
            if approval is not None:
                return success_response(data=approval_payload(policy, approval),
                                        message='Cross-certificate revocation submitted for approval')
    try:
        warnings = cross_certs.revoke(row, reason, _username(), invalidity_at)
        db.session.commit()
    except CrossCertError as e:
        db.session.rollback()
        return error_response(e.message, e.status, details={'code': e.code})
    cross_certs.announce(ca, 'revoked', row, _username(), {'reason': reason})
    from services.revocation_publication import as_data, publication_of_cross_certificate, with_publication
    publication = publication_of_cross_certificate(row)
    return success_response(
        data={**row.to_dict(), 'warnings': warnings, 'revocation_publication': as_data(publication)},
        message=with_publication('Cross-certificate revoked', publication, 'Cross-certificate revoked in UCM'))


def _give_reason(ca, row, reason, data):
    """BR 7.2.2: a cross-certificate revoked without a reason the mode publishes is given one, under
    the approval policies of its revocation; nothing else changes."""
    try:
        issuer, _record = cross_certs.reason_record(row, reason)  # CabfRefused: the app handler answers 400
    except CrossCertError as e:
        return error_response(e.message, e.status, details={'code': e.code})
    try:
        from services.approval_gate import approval_payload, queue_cross_revocation
        policy, approval = queue_cross_revocation(g.current_user, row, issuer, reason=reason, reason_only=True,
                                                  comment=data.get('approval_comment'))
    except Exception as e:
        logger.error(f"Policy evaluation failed for cross-certificate {row.id}: {e}", exc_info=True)
        return error_response('Policy evaluation failed; the revocation reason was not set', 500)
    if approval is not None:
        return success_response(data=approval_payload(policy, approval),
                                message='Revocation reason submitted for approval')
    try:
        warnings = cross_certs.give_reason(row, reason, _username())
    except CrossCertError as e:
        db.session.rollback()
        return error_response(e.message, e.status, details={'code': e.code})
    cross_certs.announce(ca, 'revocation_reason_set', row, _username(), {'reason': reason})
    return success_response(data={**row.to_dict(), 'warnings': warnings},
                            message='Revocation reason of the cross-certificate set')


@bp.route('/api/v2/cas/<int:ca_id>/cross-certificates/<int:xid>/export', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def export_cross_certificate(ca_id, xid):
    """The certificate alone, whatever its state: ``?format=pem|der``."""
    from cryptography.hazmat.primitives import serialization
    ca, row, err = _ca_and_row(ca_id, xid, readable=True)
    if err:
        return err
    fmt = (request.args.get('format') or 'pem').lower()
    if fmt not in ('pem', 'der'):
        return error_response('format must be pem or der', 400)
    try:
        cert = cross_certs.certificate_of(row)
    except CrossCertError as e:
        return error_response(e.message, e.status)
    name = ca.descr or ca.refid
    suffix = f'-cross-{row.id}'
    if fmt == 'der':
        return Response(cert.public_bytes(serialization.Encoding.DER), mimetype='application/pkix-cert',
                        headers={'Content-Disposition': content_disposition(name, f'{suffix}.cer', fallback=ca.refid)})
    return Response(cert.public_bytes(serialization.Encoding.PEM), mimetype='application/x-pem-file',
                    headers={'Content-Disposition': content_disposition(name, f'{suffix}.pem', fallback=ca.refid)})


@bp.route('/api/v2/cas/<int:ca_id>/cross-sign', methods=['POST'])
@require_auth(['write:cas'])
def cross_sign(ca_id):
    """Body (JSON): ``{subject_ca_id, validity_days?, path_length?}``. Signs the subject CA's key with this CA."""
    from fips_mode import FipsRestricted
    from services.ca import cross_signing
    issuer, _, err = _ca_and_row(ca_id)
    if err:
        return err
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response('JSON body must be an object', 400)
    subject_id = data.get('subject_ca_id')
    if isinstance(subject_id, bool) or not isinstance(subject_id, int):
        return error_response('subject_ca_id must be a CA id', 400)
    subject = db.session.get(CA, subject_id)
    if not subject:
        return error_response('Subject CA not found', 404)
    args = {}
    if 'validity_days' in data:
        args['validity_days'] = data['validity_days']
    if 'path_length' in data:
        args['path_length'] = data['path_length']
    refused = comment_error(data)
    if refused:
        return error_response(refused, 400)
    try:
        policy, approval = ca_approval.queue_cross_signing(
            g.current_user, issuer, subject, args, data.get('approval_comment'))
        if approval is not None:
            return success_response(data=approval_gate.approval_payload(policy, approval),
                                    message='Cross-signing waiting for approval')
        row, warnings = cross_signing.cross_sign(issuer, subject, username=_username(), **args)
    except approval_gate.PairApprovalConflict as e:
        db.session.rollback()
        return approval_gate.new_request_conflict(e)
    except CrossCertError as e:
        db.session.rollback()
        return error_response(e.message, e.status, details={'code': e.code})
    except FipsRestricted:
        raise
    except ValueError as e:
        db.session.rollback()
        return error_response(str(e), 400)
    except Exception:
        db.session.rollback()
        logger.error('Cross-signing failed', exc_info=True)
        return error_response('Cross-signing failed', 500)
    cross_certs.announce(subject, 'issued', row, _username(), {'issuer_ca_id': issuer.id})
    return created_response({**row.to_dict(), 'certificate': cross_certs.certificate_of(row).public_bytes(
        serialization.Encoding.PEM).decode(), 'warnings': warnings}, 'Cross-certificate issued')
