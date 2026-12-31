"""
CAs Bulk Operations
"""

from . import bp
from flask import request, g, Response
import base64
import logging

from auth import ca_scope
from auth.unified import require_auth
from utils.response import success_response, error_response
from services.audit_service import AuditService
from services.ca_service import CAService
from services.deletion_blockers import (
    MAX_BULK_IDS, MAX_EXPORT_IDS, ca_deletion_blockers, first_blocker, parse_bulk_ids,
)
from models import CA, db
from utils.cert_status import holds_certificate
from utils.p7b import p7b_from_pems
from utils.export_pems import readable_pems, skipped_headers, nothing_readable
from utils.delivered_chain import without_chain

logger = logging.getLogger(__name__)

# Cap bulk operations to keep latency bounded and prevent DoS via huge id lists.
_MAX_BULK_IDS = MAX_BULK_IDS


@bp.route('/api/v2/cas/bulk/delete', methods=['POST'])
@require_auth(['delete:cas'])
def bulk_delete_cas():
    """Bulk delete CAs"""

    ids, err = parse_bulk_ids(request.get_json())
    if err:
        return err
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'
    results = {'success': [], 'failed': []}

    for ca_id in ids:
        try:
            ca = db.session.get(CA, ca_id)
            if not ca:
                results['failed'].append({'id': ca_id, 'error': 'Not found'})
                continue

            blocker = first_blocker(ca_deletion_blockers(ca))
            if blocker:
                results['failed'].append({'id': ca_id, 'error': blocker.brief})
                continue

            # Through the service, like the unit route: the files on disk and
            # the dependent rows go with the authority instead of being
            # orphaned, and the deletion is audited per CA.
            CAService.delete_ca(ca_id=ca_id, username=username)
            results['success'].append(ca_id)
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to delete CA {ca_id}: {e}")
            results['failed'].append({'id': ca_id, 'error': 'Deletion failed'})

    AuditService.log_action(
        action='cas_bulk_deleted',
        resource_type='ca',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f"{len(results['success'])} CAs",
        details=f'Bulk deleted {len(results["success"])} CAs',
        success=True
    )

    return success_response(data=results, message=f"{len(results['success'])} CAs deleted")


@bp.route('/api/v2/cas/bulk/export', methods=['POST'])
@require_auth(['read:cas'], ca_scoped=True)
def bulk_export_cas():
    """Export selected CAs"""

    ids, ids_error = parse_bulk_ids(request.get_json(), MAX_EXPORT_IDS)
    if ids_error:
        return ids_error
    data = request.get_json()
    try:
        told, refused = without_chain(data)
    except ValueError as exc:
        return error_response(str(exc), 400)
    if refused:
        return refused

    export_format = data.get('format', 'pem').lower()
    # A CA awaiting its external certificate holds the empty sentinel,
    # which is not a certificate to export (#298)
    cas = CA.query.filter(CA.id.in_(ids), holds_certificate(CA), ca_scope.ca_filter('read:cas')).all()

    if not cas:
        return error_response('No CAs found', 404)

    if export_format not in ('pem', 'pkcs7', 'p7b'):
        return error_response('Supported formats: pem, p7b', 400)
    try:
        pems, skipped = readable_pems(((ca.id, ca.crt) for ca in cas), 'CA')
        if not pems:
            return nothing_readable(skipped, 'CA')
        headers = {**skipped_headers(skipped, 'CAs'), **told}
        headers['X-Exported-Count'] = str(len(pems))
        if export_format == 'pem':
            headers['Content-Disposition'] = 'attachment; filename="ca-certificates.pem"'
            return Response(b''.join(p if p.endswith(b'\n') else p + b'\n' for p in pems),
                            mimetype='application/x-pem-file', headers=headers)
        headers['Content-Disposition'] = 'attachment; filename="ca-certificates.p7b"'
        return Response(p7b_from_pems(pems), mimetype='application/x-pkcs7-certificates', headers=headers)
    except Exception as e:
        logger.error(f"Export failed: {e}")
        return error_response('Export failed', 500)
