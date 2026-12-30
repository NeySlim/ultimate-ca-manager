"""What a scan made of each host, written while it runs (#531).

The scan's own thread writes by batches between two waits on the network: a batch is one short
transaction (certificates, hosts, counters of the run), and nothing is held while a host is awaited.
A run cut short keeps every batch written.
"""
import json
import logging
import ssl
import time
from collections import Counter

from sqlalchemy import delete, exists, insert, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from models import Certificate, DiscoveredCertificate, DiscoveryHostResult, ScanProfile, ScanRun, db
from utils.datetime_utils import utc_now
from utils.db_locks import give_way, is_deadlock, is_lock_timeout, sqlstate
from utils.sqlite_wait import is_locked

from .fingerprint import _fingerprint
from .helpers import _parse_iso
from .reverse_dns import ABSENT

logger = logging.getLogger(__name__)

# Hosts written at most this many, or this many seconds, apart
FLUSH_ROWS, FLUSH_SECONDS = 200, 1.0
# How long a batch is tried again while another writer holds the database
LOCK_WAIT_SECONDS = 60
MAX_COLLISIONS = 5
# The hosts kept: those of the last ended scan of each profile, and of this many without a profile
# (a retry of the errors is one of them)
KEPT_AD_HOC_RUNS = 20
PRUNE_ROWS = 5000

CERTIFICATE_OUTCOMES = ('found', 'changed', 'unchanged')
FAILURE_OUTCOMES = ('tls', 'error', 'dns', 'network', 'blocked', 'timeout', 'refused')
# In the order a list sorts them: the silent addresses of a range come last
OUTCOMES = CERTIFICATE_OUTCOMES + FAILURE_OUTCOMES
# Failures to reach a TLS service at all: no record among the certificates found
UNREACHED = ('refused', 'network', 'timeout', 'dns')
# The columns of names: longer than any the DNS or TLS carries
NAMES, NAME_LENGTH = ('target', 'sni_hostname', 'dns_hostname'), 1024
_TLS_FAILURES = ('tls', 'no_cert', 'starttls', 'sni_rejected')


def failure_outcome(error_type):
    if error_type in _TLS_FAILURES:
        return 'tls'
    return error_type if error_type in FAILURE_OUTCOMES else 'error'


def _about_the_values(exc):
    """Whether the database refused what it was given, rather than failing itself."""
    if isinstance(exc, OperationalError):
        return (sqlstate(exc) or '').startswith('54')  # a PostgreSQL limit: a row or an index entry too large
    return not (isinstance(exc, DBAPIError) and exc.connection_invalidated)


def _storable(value):
    """Text from a remote server as both databases store it: no NUL, no half of a character."""
    if isinstance(value, str):
        return value.replace('\0', '\ufffd').encode('utf-8', 'replace').decode()
    return [_storable(item) for item in value] if isinstance(value, list) else value


def _key(result):
    return result['target'], result['port'], result.get('sni_hostname') or ''


class RunLedger:
    """The results of one run, from the probes to the database."""

    def __init__(self, service, run_id, profile_id, seen_at):
        self._service, self._run_id, self._profile_id, self._seen_at = service, run_id, profile_id, seen_at
        self._pending, self._last_flush, self._held = [], time.monotonic(), None
        self.scanned = self.found = self.errors = self.new = self.changed = 0
        self.outcomes = Counter()

    def add(self, result):
        self.scanned += 1
        if 'fingerprint_sha256' in result:
            self.found += 1
        elif result.get('error_type') != 'refused':
            self.errors += 1
        result = {name: _storable(value) for name, value in result.items()}
        for name in NAMES:
            if result.get(name):
                result[name] = result[name][:NAME_LENGTH]
        self._pending.append(result)

    def flush_if_due(self):
        if len(self._pending) >= FLUSH_ROWS or time.monotonic() - self._last_flush >= FLUSH_SECONDS:
            self.flush()

    def flush(self, **run_values):
        """Writes what is pending, with *run_values* on the run, then announces the certificates."""
        batch, self._pending = self._pending, []
        if any('fingerprint_sha256' in r for r in batch):
            self._held = self._service.inventory()
            db.session.rollback()
        try:
            self._store(batch, run_values)
        except Exception as e:
            if not batch or not _about_the_values(e):
                raise
            # One host's answer the database does not take: the others are written, each on its own
            logger.warning(f'Discovery scan {self._run_id}: {len(batch)} hosts written one by one: {e}')
            for result in batch:
                try:
                    self._store([result], {})
                except Exception as refused:
                    if not _about_the_values(refused):
                        raise
                    logger.error(f"Discovery scan {self._run_id}: the answer of {result['target']}:"
                                 f"{result['port']} could not be stored: {refused}")
                    self._store([self._unstorable(result)], {})
            if run_values:
                self._store([], run_values)
        self._last_flush = time.monotonic()

    def _unstorable(self, result):
        self.found -= 'fingerprint_sha256' in result
        self.errors += 'fingerprint_sha256' in result or result.get('error_type') == 'refused'
        return {**{name: result.get(name) for name in ('target', 'port', 'sni_hostname', 'protocol')},
                'error': 'UCM could not store what this host sent', 'error_type': 'internal'}

    def _store(self, batch, run_values):
        from websocket.emitters import on_discovery_cert_changed, on_discovery_new_cert
        deadline, collisions = time.monotonic() + LOCK_WAIT_SECONDS, 0
        while True:
            try:
                self.outcomes, new, changed = self._write(batch, run_values)
                break
            except Exception as e:
                db.session.rollback()
                # Another scan met the same host, or another writer holds the rows: read again and write
                collisions += isinstance(e, IntegrityError)
                if (not (isinstance(e, IntegrityError) or is_locked(e) or is_deadlock(e)
                         or is_lock_timeout(e))
                        or collisions > MAX_COLLISIONS or time.monotonic() >= deadline):
                    raise
                time.sleep(0.1)
        self.new += len(new)
        self.changed += len(changed)
        for target, port, subject, managed in new:
            if not managed:
                on_discovery_new_cert(target, port, subject)
        for event in changed:
            on_discovery_cert_changed(*event)

    def _known(self, batch):
        targets = {r['target'] for r in batch}
        if not targets:
            return {}
        rows = DiscoveredCertificate.query.filter(DiscoveredCertificate.target.in_(targets)).all()
        return {(row.target, row.port, row.sni_hostname): row for row in rows}

    def _write(self, batch, run_values):
        # A certificate being stored or deleted never waits long for a scan, nor in a circle with it
        give_way(db.session.connection())
        if self._profile_id and db.session.get(ScanProfile, self._profile_id) is None:
            self._profile_id = None  # deleted while its scan runs
        # Only a host that spoke TLS has a record among the certificates found
        recorded = [r for r in batch if r.get('error_type') not in UNREACHED]
        known = self._known(recorded)
        holders = self._holders(recorded, known)
        new, changed, rows = [], [], []
        for result in batch:
            record, error = None, None
            if 'fingerprint_sha256' in result:
                record, outcome = self._certificate(result, known, holders, new, changed)
            else:
                outcome, error = failure_outcome(result.get('error_type')), result.get('error')
                if result.get('error_type') not in UNREACHED and 'error' in result:
                    self._failure(result, known)
            rows.append((result, outcome, error, record))
        db.session.flush()
        now = utc_now()
        if rows:
            db.session.execute(insert(DiscoveryHostResult), [
                {'run_id': self._run_id, 'target': r['target'], 'port': r['port'],
                 'sni_hostname': r.get('sni_hostname') or '', 'outcome': outcome, 'error': error,
                 'discovered_certificate_id': record.id if record is not None else None, 'checked_at': now}
                for r, outcome, error, record in rows])
        outcomes = self.outcomes + Counter(outcome for _r, outcome, _e, _c in rows)
        ScanRun.query.filter_by(id=self._run_id).update({
            'targets_scanned': self.scanned, 'certs_found': self.found, 'errors': self.errors,
            'new_certs': self.new + len(new), 'changed_certs': self.changed + len(changed),
            'outcome_counts': json.dumps(outcomes), **run_values}, synchronize_session=False)
        db.session.commit()
        return outcomes, new, changed

    def _holders(self, batch, known, again=True):
        """{fingerprint: number of the certificate UCM holds it in}, read in the rows themselves: one replaced
        or deleted since the inventory was read, or since it was linked, holds the former one no longer."""
        wanted = {}
        for result in batch:
            if 'fingerprint_sha256' in result:
                fingerprint, row = result['fingerprint_sha256'], known.get(_key(result))
                # Several hosts of the batch may serve it: each may know its number
                wanted.setdefault(fingerprint, {self._held.certificate(fingerprint)}).add(
                    row and row.ucm_certificate_id)
        numbers = set().union(*wanted.values()) - {None}
        current = {number: _fingerprint(crt) for number, crt in db.session.query(
            Certificate.id, Certificate.crt).filter(Certificate.id.in_(numbers), Certificate.crt.isnot(None))
        } if numbers else {}
        listed = {f: self._held.certificate(f) for f in wanted}
        if again and any(n is not None and current.get(n) != f for f, n in listed.items()):
            # A record changed without a trace the index follows: it is built again, once
            self._service.invalidate_fingerprint_cache()
            self._held = self._service.inventory()
            return self._holders(batch, known, again=False)
        return {fingerprint: number for fingerprint, among in wanted.items()
                for number in sorted(among - {None}) if current.get(number) == fingerprint}

    def _certificate(self, result, known, holders, new, changed):
        """The record of a certificate read, and its outcome beside the previous scan's."""
        fingerprint, row = result['fingerprint_sha256'], known.get(_key(result))
        ucm_id = holders.get(fingerprint)
        managed = ucm_id is not None or self._held.is_authority(fingerprint)
        outcome = 'found'
        if row is None:
            row = DiscoveredCertificate(target=result['target'], port=result['port'],
                                        sni_hostname=result.get('sni_hostname') or '',
                                        scan_profile_id=self._profile_id, first_seen=self._seen_at)
            db.session.add(row)
            known[_key(result)] = row
            new.append((row.target, row.port, result.get('subject') or '', managed))
        elif row.fingerprint_sha256 == fingerprint:
            outcome = 'unchanged'
        elif row.fingerprint_sha256:
            outcome = 'changed'
            changed.append((row.target, row.port, row.subject or '', result.get('subject') or ''))
            row.previous_fingerprint, row.last_changed_at = row.fingerprint_sha256, self._seen_at
        row.scan_profile_id = self._profile_id or row.scan_profile_id
        row.last_seen, row.scan_error = self._seen_at, None
        row.status, row.ucm_certificate_id = 'managed' if managed else 'unmanaged', ucm_id
        row.fingerprint_sha256 = row.handshake_fingerprint = fingerprint
        for name in ('subject', 'issuer', 'serial_number', 'pem_certificate', 'protocol', 'tls_version', 'cipher'):
            setattr(row, name, result.get(name))
        row.not_before, row.not_after = _parse_iso(result.get('not_before')), _parse_iso(result.get('not_after'))
        row.presented_chain = ''.join(map(ssl.DER_cert_to_PEM_cert, result.get('presented_ders') or ())) or None
        for name in ('san_dns_names', 'san_ip_addresses', 'san_emails', 'san_uris'):
            setattr(row, name, json.dumps(result.get(name) or []))
        # A scan with the option refreshes the name: replaced when found, cleared when
        # the DNS says there is none, kept when it did not answer
        if result.get('dns_hostname'):
            row.dns_hostname = result['dns_hostname']
        elif result.get('dns_lookup') == ABSENT:
            row.dns_hostname = None
        return row, outcome

    def _failure(self, result, known):
        """The record of an endpoint that answered without a certificate UCM could read."""
        row = known.get(_key(result))
        if row is None:
            row = DiscoveredCertificate(target=result['target'], port=result['port'],
                                        sni_hostname=result.get('sni_hostname') or '',
                                        scan_profile_id=self._profile_id, first_seen=self._seen_at)
            db.session.add(row)
            known[_key(result)] = row
        row.status, row.scan_error = 'error', result.get('error')
        row.protocol, row.last_seen = result.get('protocol'), self._seen_at


def prune_host_results():
    """Removes the hosts of the scans past those kept; their runs keep their counters."""
    try:
        runs = db.session.execute(
            select(ScanRun.id, ScanRun.scan_profile_id, ScanRun.status)
            .where(exists().where(DiscoveryHostResult.run_id == ScanRun.id))
            .order_by(ScanRun.id.desc())).all()
        db.session.rollback()
        seen, gone = Counter(), []
        for run_id, profile_id, status in runs:
            if status == 'running':
                continue
            seen[profile_id] += 1
            if seen[profile_id] > (KEPT_AD_HOC_RUNS if profile_id is None else 1):
                gone.append(run_id)
        for run_id in gone:
            first = select(DiscoveryHostResult.id).where(DiscoveryHostResult.run_id == run_id).limit(PRUNE_ROWS)
            while db.session.execute(delete(DiscoveryHostResult).where(
                    DiscoveryHostResult.id.in_(first)).execution_options(synchronize_session=False)).rowcount:
                db.session.commit()
            db.session.commit()
    except Exception as e:
        # The next scan prunes again: the one that just ended is no failure for it
        db.session.rollback()
        logger.warning(f'Could not remove the hosts of earlier discovery scans: {e}')


def unlink_certificates(ids):
    """The hosts whose certificate record goes stay, without it (SQLite enforces no foreign key)."""
    db.session.execute(update(DiscoveryHostResult).where(
        DiscoveryHostResult.discovered_certificate_id.in_(ids)).values(discovered_certificate_id=None)
        .execution_options(synchronize_session=False))
