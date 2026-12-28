"""
CAs Certificates Operations (list certificates for a CA)
"""

from . import bp
from flask import request

from auth import ca_scope
from auth.unified import require_auth
from utils.cert_status import current_condition
from utils.response import success_response, error_response
from utils.pagination import paginate, parse_request_pagination
from services.ca_service import CAService
from models import Certificate, CA
from models.windows_profile import profile_names_of


@bp.route('/api/v2/cas/<int:ca_id>/certificates', methods=['GET'])
@require_auth(['read:certificates'], ca_scoped=True)
def list_ca_certificates(ca_id):
    """List certificates for this CA"""
    ca = CAService.get_ca(ca_id)
    # The CA the caller reads, and reads the certificates of (#464)
    if not ca or not ca_scope.covers(ca_scope.scope_of('read:certificates'), ca.id):
        return error_response('CA not found', 404)

    page, per_page = parse_request_pagination(default_per_page=20)

    # Filter by CA refid
    query = Certificate.query.filter(Certificate.caref == ca.refid, current_condition()).order_by(Certificate.created_at.desc())

    result = paginate(query, page, per_page)

    # Profile names read once for the page, not once per Windows certificate
    names = profile_names_of(result['items'])
    rows = [cert.to_dict(windows_profile_names=names) for cert in result['items']]
    return success_response(
        data=ca_scope.hide_unreadable_related(result['items'], rows),
        meta=result['meta']
    )
