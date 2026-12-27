"""Same-key reissue of a root CA whose certificate serial is not positive (RFC 5280 §4.1.2.2)."""
import base64
import logging

from flask import Response, g, request

from auth import ca_scope
from auth.unified import require_auth
from models import CA, db
from models.ca_previous_certificate import CAPreviousCertificate
from services.audit_service import AuditService
from services.ca import serial_reissue
from utils.json_body import optional_json_object
from utils.response import error_response, success_response
from utils.sanitize import content_disposition

from . import bp

logger = logging.getLogger(__name__)


def _username():
    user = getattr(g, 'current_user', None) or getattr(g, 'user', None)
    return getattr(user, 'username', None) or 'system'


@bp.route('/api/v2/cas/<int:ca_id>/reissue-same-key', methods=['GET'])
@require_auth(['write:cas'])
def preview_serial_reissue(ca_id):
    """Whether the CA can be reissued, and what still names its old serial; reads only."""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    # write:cas reads every CA; the certificates are named to those who read them on this CA
    readable = ca_scope.covers(ca_scope.read_scope_of('read:certificates'), ca.id)
    return success_response(data=serial_reissue.preview(ca, name_certificates=readable))


@bp.route('/api/v2/cas/<int:ca_id>/reissue-same-key', methods=['POST'])
@require_auth(['write:cas'])
def reissue_same_key(ca_id):
    """Reissue a self-signed root under a positive serial, same subject and key.

    Body (JSON): ``validity_days`` (absent: the validity left), ``acknowledge_aki`` (true to go on
    when issued certificates name the old serial in their AKI). 409 when the CA is not concerned.
    """
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    data, refused = optional_json_object()
    if refused:
        return refused
    try:
        days = serial_reissue.validity_from(data.get('validity_days'))
    except ValueError as e:
        return error_response(str(e), 400)
    old_serial = ca.serial_number
    username = _username()
    try:
        previous = serial_reissue.reissue(ca, username, validity_days=days,
                                          acknowledge_aki=data.get('acknowledge_aki') is True)
    except serial_reissue.ReissueRefused as e:
        db.session.rollback()
        return error_response(e.message, e.status, e.details)
    except Exception as e:
        db.session.rollback()
        logger.error(f"Same-key reissue of CA {ca_id} failed: {e}", exc_info=True)
        AuditService.log_ca('ca_reissued_same_key', ca, f'Same-key reissue failed for CA {ca.descr}',
                            success=False, username=username)
        return error_response('Failed to reissue the CA certificate', 500)

    AuditService.log_ca('ca_reissued_same_key', ca,
                        f'CA {ca.descr} reissued with the same key: serial {old_serial} '
                        f'replaced by {ca.serial_number} (RFC 5280 §4.1.2.2)', username=username)
    ca_dict = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca_dict, actor=username, changes={'certificate': 'reissued_same_key'})
    return success_response(data={**ca_dict, 'previous_certificate': previous.to_dict()},
                            message='CA certificate reissued with the same key')


@bp.route('/api/v2/cas/<int:ca_id>/previous-certificates/<int:row_id>', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def download_previous_certificate(ca_id, row_id):
    """A certificate the CA carried before a same-key reissue, PEM."""
    row = db.session.get(CAPreviousCertificate, row_id)
    # A CA outside the caller's read:cas scope keeps its rows unseen (#464)
    if row is None or row.ca_id != ca_id or not ca_scope.covers(ca_scope.scope_of('read:cas'), ca_id):
        return error_response('Previous certificate not found', 404)
    name = f'{row.ca.descr or row.ca.refid}-serial-{row.serial_number}'
    return Response(base64.b64decode(row.crt), mimetype='application/x-pem-file',
                    headers={'Content-Disposition': content_disposition(name, '.crt', fallback=row.ca.refid)})
