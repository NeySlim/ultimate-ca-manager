"""
Query mixin — discovered certificate and scan run retrieval helpers.
"""
import logging
from datetime import timedelta
from typing import List, Dict, Optional, Tuple

from sqlalchemy.orm import selectinload

from models import Certificate, db, DiscoveredCertificate, ScanRun
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

# The expiry views of the list and their counters in get_stats: one definition for both
EXPIRY_VIEWS = ('expired', 'expiring')
EXPIRING_DAYS = 30


def expiry_clauses(view, now):
    """The filter of an expiry view; a scan error is in neither, whatever date it kept."""
    D = DiscoveredCertificate
    if view == 'expired':
        return [D.not_after < now, D.status != 'error']
    if view == 'expiring':
        return [D.not_after > now, D.not_after <= now + timedelta(days=EXPIRING_DAYS), D.status != 'error']
    raise ValueError(f'unknown expiry view: {view}')


class QueryMixin:

    def get_all(self, limit: int = 200, offset: int = 0,
                profile_id: int = None, status=None, search: str = None,
                order_by=None, expiry: str = None) -> Tuple[List[Dict], int]:
        """Return discovered certificates with pagination. Returns (items, total).
        status can be str or list[str] for multi-select; *expiry* one of EXPIRY_VIEWS;
        *order_by* defaults to last seen first.
        """
        query = DiscoveredCertificate.query
        if profile_id:
            query = query.filter_by(scan_profile_id=profile_id)
        if status:
            if isinstance(status, list):
                query = query.filter(DiscoveredCertificate.status.in_(status))
            else:
                query = query.filter_by(status=status)
        if expiry:
            query = query.filter(*expiry_clauses(expiry, utc_now()))
        if search:
            safe_search = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            pattern = f'%{safe_search}%'
            query = query.filter(db.or_(
                DiscoveredCertificate.subject.ilike(pattern, escape='\\'),
                DiscoveredCertificate.issuer.ilike(pattern, escape='\\'),
                DiscoveredCertificate.target.ilike(pattern, escape='\\'),
                DiscoveredCertificate.serial_number.ilike(pattern, escape='\\'),
                DiscoveredCertificate.dns_hostname.ilike(pattern, escape='\\'),
                DiscoveredCertificate.sni_hostname.ilike(pattern, escape='\\'),
            ))
        total = query.count()
        order_by = order_by or [DiscoveredCertificate.last_seen.desc(), DiscoveredCertificate.id.desc()]
        rows = (query.options(selectinload(DiscoveredCertificate.ucm_certificate)
                              .load_only(Certificate.version_of_id, Certificate.replaced_at))
                .order_by(*order_by).offset(offset).limit(limit).all())
        return [r.to_dict() for r in rows], total

    def get_stats(self, profile_id: int = None) -> Dict:
        """Return summary statistics."""
        base = DiscoveredCertificate.query
        if profile_id:
            base = base.filter_by(scan_profile_id=profile_id)
        total = base.filter(DiscoveredCertificate.status != 'error').count()
        managed = base.filter_by(status='managed').count()
        unmanaged = base.filter_by(status='unmanaged').count()
        now = utc_now()  # naive UTC, like the columns it is compared with
        expired = base.filter(*expiry_clauses('expired', now)).count()
        expiring = base.filter(*expiry_clauses('expiring', now)).count()
        errors = base.filter_by(status='error').count()
        return {
            'total': total, 'managed': managed, 'unmanaged': unmanaged,
            'expired': expired, 'expiring_soon': expiring, 'errors': errors,
        }

    def get_runs(self, limit: int = 50, offset: int = 0,
                 profile_id: int = None) -> Tuple[List[Dict], int]:
        """Return scan run history."""
        query = ScanRun.query
        if profile_id:
            query = query.filter_by(scan_profile_id=profile_id)
        total = query.count()
        rows = query.order_by(ScanRun.started_at.desc()
                              ).offset(offset).limit(limit).all()
        return [r.to_dict() for r in rows], total

    def get_run(self, run_id: int) -> Optional[Dict]:
        run = db.session.get(ScanRun, run_id)
        return run.to_dict() if run else None

    def delete(self, disc_id: int) -> bool:
        row = db.session.get(DiscoveredCertificate, disc_id)
        if not row:
            return False
        db.session.delete(row)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/query.py:99: {_commit_err}", exc_info=True)
            raise
        return True

    def delete_all(self, profile_id: int = None) -> int:
        query = DiscoveredCertificate.query
        if profile_id:
            query = query.filter_by(scan_profile_id=profile_id)
        count = query.delete()
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/query.py:107: {_commit_err}", exc_info=True)
            raise
        return count
