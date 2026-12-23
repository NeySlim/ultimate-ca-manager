"""Purge of expired local ACME server orders (#303).

Orders on the built-in ACME server expire (default 7 days) but nothing ever
removed them: orders, authorizations and challenges accumulated forever.
This deletes expired non-issued orders with their authorizations and
challenges, plus orphaned expired authorizations (standalone pre-authz).
Orders that reached ``valid`` are kept: they carry the link to the issued
certificate and serve as history.
"""
import logging
from datetime import timedelta

from models import db
from models.acme_models import AcmeAuthorization, AcmeChallenge, AcmeOrder
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

# Deleted per pass, each its own transaction: short on huge backlogs
BATCH_LIMIT = 500
# Passes of one run, so it ends whatever arrives meanwhile: 50 000 rows of each kind
MAX_PASSES = 100
# Passes of a purge an administrator waits for
REQUEST_PASSES = 10

# A device registers, then orders at once: its account is unused past this
DEVICE_ACCOUNT_GRACE = timedelta(days=1)

_PURGEABLE_STATUSES = ('pending', 'ready', 'processing', 'invalid')


def _delete_authz(authz):
    AcmeChallenge.query.filter_by(
        authorization_id=authz.authorization_id).delete(synchronize_session=False)
    db.session.delete(authz)


def purge_expired_orders(limit: int = BATCH_LIMIT, passes: int = MAX_PASSES) -> dict:
    """Delete expired, non-issued local orders, *limit* of each kind per transaction, until none is
    left or *passes* are done. Returns counters."""
    total = {'orders': 0, 'authorizations': 0, 'challenges': 0}
    for _ in range(passes):
        stats, more = _purge_pass(limit)
        for key, count in stats.items():
            total[key] += count
        if not more:
            break
    if any(total.values()):
        logger.info(
            "ACME order purge: removed %(orders)d orders, "
            "%(authorizations)d authorizations, %(challenges)d challenges",
            total,
        )
    return total


def _purge_pass(limit: int):
    """One transaction of the purge: its counters, and whether a kind filled its batch."""
    now = utc_now()
    stats = {'orders': 0, 'authorizations': 0, 'challenges': 0}

    orders = (AcmeOrder.query
              .filter(AcmeOrder.expires < now,
                      AcmeOrder.status.in_(_PURGEABLE_STATUSES))
              .order_by(AcmeOrder.id)
              .limit(limit).all())
    for order in orders:
        for authz in list(order.authorizations):
            stats['challenges'] += AcmeChallenge.query.filter_by(
                authorization_id=authz.authorization_id
            ).count()
            _delete_authz(authz)
            stats['authorizations'] += 1
        db.session.delete(order)
        stats['orders'] += 1

    # Orphaned expired authorizations (standalone pre-authz, or left behind
    # by rows deleted before this purge existed).
    orphans = (AcmeAuthorization.query
               .filter(AcmeAuthorization.expires < now,
                       AcmeAuthorization.order_id.is_(None),
                       AcmeAuthorization.status != 'valid')
               .order_by(AcmeAuthorization.id)
               .limit(limit).all())
    for authz in orphans:
        stats['challenges'] += AcmeChallenge.query.filter_by(
            authorization_id=authz.authorization_id
        ).count()
        _delete_authz(authz)
        stats['authorizations'] += 1

    # Siblings deprovisioned at validation time since 2.217, but rows
    # validated earlier (or valid orders kept as history) still store
    # pending/processing challenges next to the valid one — dead state the
    # UI would keep showing (#303 follow-up). Delete them here.
    stale = (AcmeChallenge.query
             .join(AcmeAuthorization,
                   AcmeChallenge.authorization_id == AcmeAuthorization.authorization_id)
             .filter(AcmeAuthorization.status == 'valid',
                     AcmeChallenge.status.in_(('pending', 'processing')))
             .limit(limit).all())
    for challenge in stale:
        db.session.delete(challenge)
    stats['challenges'] += len(stale)

    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        logger.error(f"ACME order purge failed: {exc}")
        raise
    return stats, limit in (len(orders), len(orphans), len(stale))


def purge_unused_device_accounts(limit: int = BATCH_LIMIT, passes: int = MAX_PASSES) -> int:
    """Delete the device accounts that hold no order any more: anyone may register one, and only an
    order that issued keeps it (the expired others are deleted above). Returns how many."""
    total = 0
    for _ in range(passes):
        found, deleted = _purge_accounts_pass(limit)
        total += deleted
        if found < limit:
            break
    if total:
        logger.info("ACME purge: removed %d device account(s) without order", total)
    return total


def _purge_accounts_pass(limit: int):
    """One transaction: how many accounts were found unused, and how many were deleted."""
    from models.acme_models import AcmeAccount, AcmeClientOrder
    unused = (
        AcmeAccount.device_attestation.is_(True),
        AcmeAccount.created_at < utc_now() - DEVICE_ACCOUNT_GRACE,
        ~db.session.query(AcmeOrder.id).filter(AcmeOrder.account_id == AcmeAccount.account_id).exists(),
        ~db.session.query(AcmeAuthorization.id).filter(
            AcmeAuthorization.account_id == AcmeAccount.account_id).exists(),
        ~db.session.query(AcmeClientOrder.id).filter(
            AcmeClientOrder.account_id == AcmeAccount.account_id).exists(),
    )
    ids = [i for (i,) in db.session.query(AcmeAccount.id).filter(*unused).order_by(AcmeAccount.id).limit(limit)]
    if not ids:
        return 0, 0
    try:
        # The conditions again: an order placed since the read keeps its account
        deleted = AcmeAccount.query.filter(AcmeAccount.id.in_(ids), *unused).delete(synchronize_session=False)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        logger.error(f"ACME device account purge failed: {exc}")
        raise
    return len(ids), deleted


def scheduled_purge():
    """Scheduler entry point: expired orders, device accounts without any, then spent nonces."""
    stats = purge_expired_orders()
    stats['device_accounts'] = purge_unused_device_accounts()
    from services.acme.mixins.nonce import purge_nonces
    stats['nonces'] = purge_nonces()
    return stats
