"""
Certificates Stats Routes
/api/v2/certificates/stats - Certificate statistics endpoints
/api/v2/certificates/compliance - Compliance statistics endpoints
"""

from datetime import timedelta
from flask import request
from auth.ca_scope import scope_condition, scope_of
from auth.unified import require_auth
from sqlalchemy import and_, or_
from models import Certificate, CA, db
from utils.cert_status import (
    count_rows, expired_condition, holds_certificate, issued_certificates,
    orphan_condition, revoked_condition,
)
from services.cert.chain_revocation import chain_revoked_bucket, sound_expiring_condition, sound_valid_condition
from utils.response import success_response
from utils.datetime_utils import utc_now
from . import bp


@bp.route('/api/v2/certificates/stats', methods=['GET'])
@require_auth(['read:certificates'], ca_scoped=True)
def get_certificate_stats():
    """Get certificate statistics"""

    now = utc_now()

    # The cards are filters, so they partition: see utils/cert_status. The
    # orphan card is counted over the whole set, like every other card, instead
    # of over the page on screen (#345 review). One statement for all of them.
    scope = scope_of('read:certificates')
    cert = and_(holds_certificate(), scope_condition(scope))
    counts = count_rows({
        'total': cert,
        'valid': and_(cert, sound_valid_condition(now)),
        'expiring': and_(cert, sound_expiring_condition(now)),
        'expired': and_(cert, expired_condition(now)),
        'revoked': and_(cert, revoked_condition()),
        'orphan': and_(cert, orphan_condition()),
        # Neither revoked nor expired, under a revoked CA (#479): the fifth part, out of valid and expiring
        'chain_revoked': and_(cert, chain_revoked_bucket(now)),
    })
    base_query = issued_certificates(scope=scope)

    # Distinct issuance sources actually present, so the list "source" filter
    # can offer exactly the values that exist (NULL is surfaced as 'manual').
    source_rows = base_query.with_entities(Certificate.source).distinct().all()
    sources = sorted({(row[0] or 'manual') for row in source_rows})

    return success_response(data={
        **counts,
        'sources': sources
    })


@bp.route('/api/v2/certificates/compliance', methods=['GET'])
@require_auth(['read:certificates'], ca_scoped=True)
def get_compliance_stats():
    """Average compliance score and grade distribution over the active certificates, the
    population of ``/dashboard/compliance``, scored in SQL (services/compliance_sql.py)."""
    from services.dashboard_aggregates import compliance_score
    return success_response(data=compliance_score(db.session, where=(scope_condition(scope_of('read:certificates')),)))
