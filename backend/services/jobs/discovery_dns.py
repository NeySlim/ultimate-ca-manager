"""The reverse DNS resolution of the certificates found, as a background job (#461).

Each host is looked up once, under a bound on lookups in flight and a deadline per lookup;
the worker threads only resolve, the job's own thread writes the names by batches. A name found
replaces the stored one, a definitive "no name" clears it, a time-out or a failure keeps it.
"""
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice

from services.jobs import SLOT_DISCOVERY_DNS, JobOutcome, JobType, register

KIND = 'discovery_dns'
# Names written to the database at most this many rows or seconds apart
BATCH_ROWS = 200
BATCH_SECONDS = 1.0


def params_of(profile_id=None, ids=None, concurrency=None, timeout=None):
    from services.discovery import reverse_dns
    if ids:
        scope = f'{len(ids)} selected'
    elif profile_id:
        scope = f'profile {profile_id}'
    else:
        scope = 'all'
    return {'scope': scope, 'profile_id': profile_id, 'ids': list(ids) if ids else None,
            'concurrency': concurrency or reverse_dns.DEFAULT_CONCURRENCY,
            'timeout': timeout or reverse_dns.DEFAULT_TIMEOUT}


def _rows(params):
    """(id, target, dns_hostname) of the certificates in scope: every one found but those in
    error, or one profile's, or the ids asked for whatever their state."""
    from models import db, DiscoveredCertificate as D
    query = db.session.query(D.id, D.target, D.dns_hostname)
    if params.get('ids'):
        query = query.filter(D.id.in_(params['ids']))
    else:
        query = query.filter(D.status != 'error', D.fingerprint_sha256.isnot(None))
        if params.get('profile_id'):
            query = query.filter(D.scan_profile_id == params['profile_id'])
    rows = query.order_by(D.id).all()
    db.session.rollback()
    return rows


def _write(changes):
    """Write {id: name or None}: one UPDATE per distinct value, committed."""
    from sqlalchemy import update
    from models import db, DiscoveredCertificate as D
    from services.jobs.runner import _waiting_for_writers
    by_value = {}
    for row_id, name in changes.items():
        by_value.setdefault(name, []).append(row_id)

    def write():
        for name, ids in by_value.items():
            db.session.execute(update(D).where(D.id.in_(ids)).values(dns_hostname=name))
        db.session.commit()
    _waiting_for_writers(write)


def run(ctx):
    from services.discovery import reverse_dns
    params = ctx.params
    rows = _rows(params)
    by_target = {}
    for row_id, target, stored in rows:
        by_target.setdefault(target, []).append((row_id, stored))
    counts = {'updated': 0, 'cleared': 0, 'failed': 0}
    done = 0
    ctx.progress(done=0, total=len(rows), phase='resolving', counts=counts)

    concurrency = int(params.get('concurrency') or reverse_dns.DEFAULT_CONCURRENCY)
    timeout = float(params.get('timeout') or reverse_dns.DEFAULT_TIMEOUT)
    # In flight: the workers' lookups and those given up on, never more than `concurrency`
    slots = threading.BoundedSemaphore(concurrency)
    changes = {}
    last_write = time.monotonic()
    targets = iter(by_target)

    def lookup(target):
        return target, reverse_dns.reverse_lookup(target, timeout=timeout, slots=slots)

    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix='rdns-job') as pool:
        futures = {pool.submit(lookup, t) for t in islice(targets, concurrency * 2)}
        while futures:
            finished, futures = wait(futures, return_when=FIRST_COMPLETED)
            for future in finished:
                target, (outcome, name) = future.result()
                for row_id, stored in by_target[target]:
                    done += 1
                    if outcome == reverse_dns.UNKNOWN:
                        counts['failed'] += 1
                        continue
                    new = name if outcome == reverse_dns.FOUND else None
                    if new != stored:
                        changes[row_id] = new
                        counts['updated'] += 1
                        if new is None:
                            counts['cleared'] += 1
            futures.update(pool.submit(lookup, t) for t in islice(targets, len(finished)))
            if (len(changes) >= BATCH_ROWS or not futures
                    or time.monotonic() - last_write >= BATCH_SECONDS):
                # The batch is written before the progress that may stop the run on a cancellation
                if changes:
                    _write(changes)
                    changes = {}
                last_write = time.monotonic()
                ctx.progress(done=done, counts=counts)

    data = {'scope': params.get('scope'), 'total': len(rows), **counts}
    return JobOutcome(
        code=200, message=f"Updated {counts['updated']} of {len(rows)} DNS hostnames", data=data,
        audit_details=(f"Resolved {len(rows)} certificates ({params.get('scope')}): "
                       f"{counts['updated']} updated, {counts['cleared']} cleared, "
                       f"{counts['failed']} unanswered"))


register(JobType(
    kind=KIND, slot=SLOT_DISCOVERY_DNS, permission='admin:system', run=run,
    label='Reverse DNS resolution', audit_action='discovery_bulk_dns', resource_type='discovery',
    resource_param='scope', node_bound=True,
    messages={'executor_lost': 'The resolution stopped before the end: run it again',
              'not_taken': 'The resolution was never started: run it again',
              'cancelled': 'The resolution was cancelled',
              'error': 'Reverse DNS resolution failed'}))
