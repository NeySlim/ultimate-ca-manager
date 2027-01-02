"""
Query mixin — discovered certificate and scan run retrieval helpers.
"""
import logging
from datetime import timedelta
from typing import List, Dict, Optional, Tuple

from sqlalchemy.orm import selectinload, defer

from models import Certificate, db, DiscoveredCertificate, DiscoveryHostResult, ScanRun
from utils.cooperative import give_turn
from utils.datetime_utils import utc_isoformat, utc_now

from .ledger import unlink_certificates

from utils.export_slices import in_slices

logger = logging.getLogger(__name__)

# The expiry views of the list and their counters in get_stats: one definition for both
EXPIRY_VIEWS = ('expired', 'expiring')
EXPIRING_DAYS = 30
# Hosts of a run read at a time by its export
EXPORT_PAGE = 2000


def expiry_clauses(view, now):
    """The filter of an expiry view; a scan error is in neither, whatever date it kept."""
    D = DiscoveredCertificate
    if view == 'expired':
        return [D.not_after < now, D.status != 'error']
    if view == 'expiring':
        return [D.not_after > now, D.not_after <= now + timedelta(days=EXPIRING_DAYS), D.status != 'error']
    raise ValueError(f'unknown expiry view: {view}')


def _contains(search, *columns):
    safe = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return db.or_(*(column.ilike(f'%{safe}%', escape='\\') for column in columns))


# The certificate a host of a run presented, as its line names it
_HOST_CERTIFICATE = (DiscoveredCertificate.subject, DiscoveredCertificate.issuer, DiscoveredCertificate.not_after,
                     DiscoveredCertificate.status, DiscoveredCertificate.dns_hostname)


def _host_dict(row, subject, issuer, not_after, status, dns_hostname):
    return {
        'id': row.id, 'target': row.target, 'port': row.port, 'sni_hostname': row.sni_hostname or None,
        'outcome': row.outcome, 'error': row.error, 'checked_at': utc_isoformat(row.checked_at),
        'certificate': None if status is None else {
            'id': row.discovered_certificate_id, 'subject': subject, 'issuer': issuer,
            'not_after': utc_isoformat(not_after), 'status': status, 'dns_hostname': dns_hostname},
    }


class QueryMixin:

    def get_all(self, limit: int = 200, offset: int = 0,
                profile_id: int = None, status=None, search: str = None,
                order_by=None, expiry: str = None) -> Tuple[List[Dict], int]:
        """Return discovered certificates with pagination. Returns (items, total).
        status can be str or list[str] for multi-select; *expiry* one of EXPIRY_VIEWS;
        *order_by* defaults to last seen first.
        """
        query = self._matching(profile_id, status, search, expiry)
        total = query.count()
        order_by = order_by or [DiscoveredCertificate.last_seen.desc(), DiscoveredCertificate.id.desc()]
        rows = (query.options(selectinload(DiscoveredCertificate.ucm_certificate)
                              .load_only(Certificate.version_of_id, Certificate.replaced_at))
                .order_by(*order_by).offset(offset).limit(limit).all())
        return [r.to_dict() for r in rows], total

    def export_items(self, limit: int, profile_id: int = None, status=None, search: str = None,
                     expiry: str = None):
        """``get_all`` for a file: ``(items, count)``, the items read a slice at a time, without
        the certificate and chain a scan stored. ``count()``, once they are read, is how many they
        are, or how many matched when the file caps them."""
        query = self._matching(profile_id, status, search, expiry)
        total = query.count()
        # A column no index covers: the ids come by the access path of the whole rows
        ids = [row.id for row in query.with_entities(DiscoveredCertificate.id, DiscoveredCertificate.subject)
               .order_by(DiscoveredCertificate.last_seen.desc(), DiscoveredCertificate.id.desc())
               .limit(limit).all()]
        rows = query.options(
            selectinload(DiscoveredCertificate.ucm_certificate)
            .load_only(Certificate.version_of_id, Certificate.replaced_at),
            defer(DiscoveredCertificate.pem_certificate, raiseload=True),
            defer(DiscoveredCertificate.presented_chain, raiseload=True))
        written = 0

        def file_items():
            nonlocal written
            for chunk in in_slices(ids, lambda part: rows.filter(DiscoveredCertificate.id.in_(part)).all()):
                written += len(chunk)
                for row in chunk:
                    yield row.to_dict()

        return file_items(), lambda: total if total > limit else written

    @staticmethod
    def _matching(profile_id, status, search, expiry):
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
            query = query.filter(_contains(
                search, DiscoveredCertificate.subject, DiscoveredCertificate.issuer, DiscoveredCertificate.target,
                DiscoveredCertificate.serial_number, DiscoveredCertificate.dns_hostname,
                DiscoveredCertificate.sni_hostname))
        return query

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
        if run is None:
            return None
        kept = db.session.query(DiscoveryHostResult.id).filter_by(run_id=run_id).first() is not None
        return {**run.to_dict(), 'hosts_kept': kept or run.status == 'running'}

    @staticmethod
    def _hosts_query(run_id, outcomes=None, search=None):
        query = (db.session.query(DiscoveryHostResult, *_HOST_CERTIFICATE)
                 .outerjoin(DiscoveredCertificate,
                            DiscoveredCertificate.id == DiscoveryHostResult.discovered_certificate_id)
                 .filter(DiscoveryHostResult.run_id == run_id))
        if outcomes:
            query = query.filter(DiscoveryHostResult.outcome.in_(outcomes))
        if search:
            query = query.filter(_contains(
                search, DiscoveryHostResult.target, DiscoveryHostResult.sni_hostname, DiscoveryHostResult.error,
                DiscoveredCertificate.subject, DiscoveredCertificate.dns_hostname))
        return query

    def get_run_hosts(self, run_id: int, limit: int = 50, offset: int = 0, outcomes=None,
                      search: str = None, order_by=None) -> Tuple[List[Dict], int]:
        """The hosts a run handled so far, in the order they ended by default: (items, total)."""
        query = self._hosts_query(run_id, outcomes, search)
        rows = query.order_by(*(order_by or [DiscoveryHostResult.id])).offset(offset).limit(limit).all()
        return [_host_dict(*row) for row in rows], query.count()

    def iter_run_hosts(self, run_id: int, outcomes=None, search: str = None):
        """Every host of a run, by pages: a run holds up to 65 536."""
        last = 0
        while True:
            rows = (self._hosts_query(run_id, outcomes, search).filter(DiscoveryHostResult.id > last)
                    .order_by(DiscoveryHostResult.id).limit(EXPORT_PAGE).all())
            for row in rows:
                give_turn()
                yield _host_dict(*row)
            if len(rows) < EXPORT_PAGE:
                return
            last = rows[-1][0].id
            db.session.expunge_all()

    def delete(self, disc_id: int) -> bool:
        row = db.session.get(DiscoveredCertificate, disc_id)
        if not row:
            return False
        unlink_certificates([disc_id])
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
        unlink_certificates(query.with_entities(DiscoveredCertificate.id).scalar_subquery())
        count = query.delete()
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/query.py:107: {_commit_err}", exc_info=True)
            raise
        return count
