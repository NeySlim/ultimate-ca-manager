"""ACME client orders left behind: cut short by a restart, or pending past any use."""
import logging
from datetime import timedelta

from sqlalchemy import and_, or_

from models import db
from models.acme_models import AcmeClientOrder
from services.acme.ca_word import PENDING_KEPT, NoWord
from services.acme.order_lease import LEASE_DURATION, OrderLease
from services.scheduler_leader import cluster_utc_now

logger = logging.getLogger(__name__)

INTERRUPTED = ('Interrupted by a restart of UCM before validation: verify the challenges '
               'again, or delete the order')
# A CA takes a finalize request until the order expires (RFC 8555 §7.1.3), then may take days to issue
# and answer: a renewal's order that holds the key it sent is kept a month past that
SENT_KEY_KEPT = timedelta(days=30)
# Kept as long again when the last reading does not say that no certificate is there
LAST_READING_KEPT = 2 * SENT_KEY_KEPT
# When the CA gave no expiry: the longest life of an order among public CAs
LONGEST_ORDER = timedelta(days=90)
# The auto-poll refreshes updated_at during its DNS wait: a fresher order may be another instance's
PROCESSING_IDLE = timedelta(minutes=15)


def _not_proxy():
    return or_(AcmeClientOrder.is_proxy_order.is_(None), AcmeClientOrder.is_proxy_order.is_(False))


def _no_live_lease(now):
    return or_(AcmeClientOrder.renewal_claimed_at.is_(None),
               AcmeClientOrder.renewal_claimed_at < now - LEASE_DURATION)


def recover_interrupted_orders() -> int:
    """At startup and every 15 minutes: an order the automatic path left ``processing``
    goes back to ``pending``, with a message. A finalization (pending key or live lease) and a
    renewal's own order, resumed by their own paths, and proxy orders are left as they are, and
    so is an order updated in the last 15 minutes: an instance sharing the database may be
    polling it."""
    now = cluster_utc_now()  # the clock order leases are written on
    candidates = (
        AcmeClientOrder.status == 'processing', _not_proxy(), _no_live_lease(now),
        AcmeClientOrder.renewal_of_order_id.is_(None), AcmeClientOrder._pending_key.is_(None),
    )
    idle = or_(AcmeClientOrder.updated_at.is_(None), AcmeClientOrder.updated_at < now - PROCESSING_IDLE)
    # Already conditional: a second executor matches no row once the first committed
    count = AcmeClientOrder.query.filter(*candidates, idle).update(
        {'status': 'pending', 'error_message': INTERRUPTED}, synchronize_session=False)
    db.session.commit()
    if count:
        logger.warning("%s ACME order(s) interrupted by a restart set back to pending", count)
    active = AcmeClientOrder.query.filter(*candidates).count()
    if active:
        logger.info("%s processing ACME order(s) updated in the last 15 minutes left as they are: "
                    "another instance may be polling them", active)
    return count


def scheduled_order_recovery() -> dict:
    """Scheduler task: an order a restart cut short resumes within about 15 minutes of its last
    activity, the proxy TXT deletions a restart lost are dispatched again, and the key changes of CA
    accounts cut short are finished."""
    from services.acme.account_key_change import finish_left_changes
    from services.acme.acme_proxy_service import AcmeProxyService
    count = recover_interrupted_orders()
    settled = finish_left_changes()
    released = AcmeProxyService.release_lost_txt_deletions()
    if not count and not released and not settled:
        return {'status': 'skipped', 'reason': 'no_interrupted_order'}
    reason = '; '.join(part for part in (
        count and f'{count} order(s) set back to pending',
        released and f'TXT records of {released} proxy order(s) released',
        settled and f'key change of {settled} CA account(s) finished') if part)
    return {'status': 'ok', 'reason': reason, 'recovered': count, 'txt_released': released, 'key_changes': settled}


def delete_order(order) -> list:
    """Stage the removal of ``order``: its TXT records, then the row; the caller commits.
    Returns what the audit entry should add: TXT records left, revocations abandoned."""
    from services.acme.acme_client_service import AcmeClientService
    notes = []
    if order.challenge_type == 'dns-01' and order.dns_provider_id:
        try:
            ok, message = AcmeClientService.cleanup_dns_challenge(order)  # no CA account: it may be gone
        except Exception as exc:
            ok, message = False, str(exc)
        if not ok:
            logger.warning("TXT records of ACME order %s not removed: %s", order.id, message)
            notes.append(f'TXT records not removed: {message}')
    if order.holds_sent_key:
        logger.warning("ACME order %s deleted with the key it sent to the CA", order.id)
        notes.append('it held a key sent to the CA: a certificate issued for that key can no longer be imported')
    owed = len(order.upstream_revocations_list)
    if owed:  # never refused: the operator chose to drop the order
        logger.warning("ACME order %s deleted with %s revocation(s) the CA never confirmed", order.id, owed)
        notes.append(f'{owed} upstream revocation(s) abandoned')
    # SQLite enforces no foreign key: the orders its renewals opened stop naming it here
    AcmeClientOrder.query.filter_by(renewal_of_order_id=order.id).update(
        {AcmeClientOrder.renewal_of_order_id: None}, synchronize_session=False)
    db.session.delete(order)
    return notes


def _may_still_issue(order, unreachable) -> bool:
    """One last reading before the key goes: the CA has the certificate, or still works on it, or does
    not answer. ``unreachable``: the accounts whose CA did not in this pass, not asked again."""
    from services.acme.acme_client_service import AcmeClientService
    account = order.acme_client_account_id
    if account in unreachable:
        return True
    try:
        client = AcmeClientService.for_existing_order(order)
        return client is None or client.fetch_order_state(order) in ('valid', 'processing')
    except NoWord as exc:  # this order alone: the CA may still speak of the others
        logger.warning("ACME order %s not read before its removal, put off: %s", order.id, exc)
        return True
    except Exception as exc:
        db.session.rollback()
        logger.warning("ACME order %s not read before its removal, put off: %s", order.id, exc)
        unreachable.add(account)
        return True


def _purge_kept_renewal_orders(now) -> int:
    """Remove the orders of renewals kept for the request they sent, SENT_KEY_KEPT after their expiry at
    the CA; LAST_READING_KEPT for one that may still renew the certificate. Under the lease of the
    order they renew: a renewal may be finishing one."""
    from services.audit.staging import stage_audit_entry
    kept = AcmeClientOrder.query.filter(
        AcmeClientOrder.renewal_of_order_id.isnot(None),
        or_(AcmeClientOrder._pending_key.isnot(None), AcmeClientOrder.sent_csr.isnot(None)),
        AcmeClientOrder.status != 'issued', _not_proxy(),
        AcmeClientOrder.created_at < now - SENT_KEY_KEPT).all()
    ended = {order.id: order.expires_at or order.created_at + LONGEST_ORDER for order in kept}
    over = [(order.id, order.renewal_of_order_id) for order in kept if ended[order.id] < now - SENT_KEY_KEPT]
    removed, unreachable = 0, set()
    for order_id, parent_id in over:
        lease = OrderLease.take(parent_id)
        if lease is None:
            continue
        try:
            order = db.session.get(AcmeClientOrder, order_id)
            if order is None or order.status == 'issued':
                continue
            if (order.awaits_certificate and ended[order_id] >= now - LAST_READING_KEPT
                    and not order.renewed_since(db.session.get(AcmeClientOrder, parent_id))
                    and _may_still_issue(order, unreachable)):
                continue
            if not lease.refresh():  # the reading may have been long
                continue
            name = order.primary_domain
            notes = delete_order(order)
            stage_audit_entry(
                action='acme_order_cancel', resource_type='acme_order', resource_id=str(order_id), resource_name=name,
                details='; '.join([f'Removed ACME order {order_id}, left by a renewal of order {parent_id} and expired '
                                   f'at the CA for more than {SENT_KEY_KEPT.days} days'] + notes))
            db.session.commit()
            removed += 1
        finally:
            lease.release()
    return removed


def purge_stale_pending_orders() -> int:
    """Remove the orders pending, or refused at finalize, for more than 7 days whose CA order has
    expired, or whose expiry is unknown; one holding a key it sent only if a renewal opened it, long
    after its expiry (``_purge_kept_renewal_orders``): the CA may have certified that key. So for every
    order of a renewal whose request was sent: they bound the orders opened beside."""
    from services.audit.staging import stage_audit_entry
    now = cluster_utc_now()  # the clock order leases are written on
    stale = [order for order in AcmeClientOrder.query.filter(
        or_(AcmeClientOrder.status == 'pending',
            and_(AcmeClientOrder.status == 'ready', AcmeClientOrder._finalize_problem.isnot(None),
                 AcmeClientOrder.certificate_id.is_(None))),
        _not_proxy(), _no_live_lease(now),
        or_(AcmeClientOrder._pending_key.is_(None), AcmeClientOrder._finalize_problem.isnot(None)),
        AcmeClientOrder.created_at < now - PENDING_KEPT,
        or_(AcmeClientOrder.expires_at.is_(None), AcmeClientOrder.expires_at < now),
    ) if not (order.holds_sent_key or (order.renewal_of_order_id and order.awaits_certificate))]
    for order in stale:
        order_id, name = order.id, order.primary_domain
        notes = delete_order(order)
        stage_audit_entry(action='acme_order_cancel', resource_type='acme_order', resource_id=str(order_id),
                          resource_name=name,
                          details='; '.join([f'Removed ACME order {order_id}, pending for more than 7 days']
                                            + notes))
    db.session.commit()
    if stale:
        logger.info("Removed %s ACME order(s) pending for more than 7 days", len(stale))
    return len(stale) + _purge_kept_renewal_orders(now)
