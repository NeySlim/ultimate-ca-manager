"""
Scanner mixin — async scan orchestration and core scan logic.
"""
import itertools
import threading
import time
import ipaddress
import logging
from datetime import timedelta
from functools import partial
from typing import List, Tuple
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

from models import db, ScanRun, ScanProfile
from utils.datetime_utils import utc_now

from .helpers import (_validate_port, _scan_semaphore, _MAX_CONCURRENT_SCANS,
                      _MAX_SCAN_HOSTS, _MAX_SCAN_JOBS, _parse_target)
from . import ledger as _ledger
from .ledger import RunLedger, prune_host_results

logger = logging.getLogger(__name__)


def _windowed(checks, max_workers, ledger):
    """(key, result) of each (key, check), as they end; what the ledger holds is written in time
    even while no check ends."""
    window = max(max_workers * 4, 64)
    checks = iter(checks)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        pending = {pool.submit(check): key for key, check in itertools.islice(checks, window)}
        while pending:
            done, _waiting = wait(pending, timeout=_ledger.FLUSH_SECONDS, return_when=FIRST_COMPLETED)
            for future in done:
                yield pending.pop(future), future.result()
            ledger.flush_if_due()
            # Refill the window with one new probe per completed one
            pending.update((pool.submit(check), key) for key, check in itertools.islice(checks, len(done)))


def _names_to_try(result, protocol, sni_jobs):
    """The names of a certificate an address presented: each may be served another one."""
    if 'fingerprint_sha256' not in result:
        return
    try:
        ipaddress.ip_address(result['target'])
    except ValueError:
        return  # Only SNI-probe IP targets
    for san in (result.get('san_dns_names') or [])[:20]:
        if not san.startswith('*.') and san != result['target']:
            sni_jobs.setdefault((result['target'], result['port'], san),
                                (result['fingerprint_sha256'], result.get('protocol', protocol)))


class _Progress:
    """The progress event of a run, every 10 hosts or 3 seconds."""

    def __init__(self, run_id, ledger):
        self._run_id, self._ledger, self._last = run_id, ledger, time.time()

    def show(self, total):
        from websocket.emitters import on_discovery_scan_progress
        if self._ledger.scanned % 10 == 0 or (time.time() - self._last) > 3:
            on_discovery_scan_progress(self._run_id, self._ledger.scanned, total, self._ledger.found)
            self._last = time.time()


class ScannerMixin:

    def start_scan(self, targets: List[str], ports: List[int] = None,
                   profile_id: int = None, triggered_by: str = 'manual',
                   triggered_by_user: str = None, app=None,
                   timeout: int = None, max_workers: int = None,
                   resolve_dns: bool = False, protocol: str = 'auto') -> int:
        """Start an async scan. Returns scan_run_id immediately."""
        if not _scan_semaphore.acquire(blocking=False):
            raise ValueError(
                f"Too many concurrent scans (max {_MAX_CONCURRENT_SCANS}). "
                "Please wait for existing scans to complete."
            )
        try:
            return self._prepare_and_launch_scan(
                targets, ports, profile_id, triggered_by,
                triggered_by_user, app, timeout, max_workers, resolve_dns, protocol
            )
        except Exception:
            _scan_semaphore.release()
            raise

    def _prepare_and_launch_scan(self, targets, ports, profile_id, triggered_by,
                                  triggered_by_user, app, timeout, max_workers,
                                  resolve_dns, protocol='auto') -> int:
        """Build job list and launch scan thread. Caller holds _scan_semaphore."""
        if ports is None:
            ports = [443]
        # Validate ports
        ports = [_validate_port(p) for p in ports]
        ports = [p for p in ports if p > 0] or [443]
        scan_timeout = timeout or self.timeout
        scan_workers = max_workers or self.max_workers

        # Build job list — auto-expand CIDR notation in targets
        jobs = []
        for raw in targets:
            raw = raw.strip()
            if not raw:
                continue
            # Detect CIDR notation (e.g. 192.168.1.0/24)
            if '/' in raw and ':' not in raw:
                try:
                    network = ipaddress.ip_network(raw, strict=False)
                    host_count = network.num_addresses - 2 if network.num_addresses > 2 else network.num_addresses
                    if host_count > _MAX_SCAN_HOSTS:
                        raise ValueError(
                            f"Subnet {raw} expands to {host_count} hosts "
                            f"(max {_MAX_SCAN_HOSTS} per scan)"
                        )
                    for ip in network.hosts():
                        for p in ports:
                            jobs.append((str(ip), p))
                    continue
                except ValueError as e:
                    # Re-raise our own cap error; swallow only genuine parse failures
                    if 'max' in str(e):
                        raise
                    pass  # Not a valid CIDR, fall through to normal parse

            host, custom_port = _parse_target(raw)
            if not host:
                continue
            scan_ports = [custom_port] if custom_port else ports
            for p in scan_ports:
                jobs.append((host, p))

        jobs = list(dict.fromkeys(jobs))  # a host listed twice, or in two ranges, is checked once

        # Cap total probes, not just hosts per subnet: a /16 across 9 ports is
        # ~590k probes — unfinishable within any realistic schedule interval
        if len(jobs) > _MAX_SCAN_JOBS:
            raise ValueError(
                f"Scan expands to {len(jobs)} host/port probes "
                f"(max {_MAX_SCAN_JOBS} per scan): narrow the subnet or the port list"
            )

        # Create scan run record
        from config.settings import Config
        from services.scheduler_leader import cluster_utc_now
        run = ScanRun(
            scan_profile_id=profile_id,
            node_id=Config.NODE_ID,
            started_at=cluster_utc_now(),  # compared with cluster_nodes.started_at (HA)
            total_targets=len(jobs),
            triggered_by=triggered_by,
            triggered_by_user=triggered_by_user,
            timeout=scan_timeout,
            max_workers=scan_workers,
            resolve_dns=resolve_dns,
            outcome_counts='{}',
        )
        db.session.add(run)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/scanner.py:88: {_commit_err}", exc_info=True)
            raise
        run_id = run.id

        # Launch background thread
        thread = threading.Thread(
            target=self._execute_scan,
            args=(run_id, jobs, profile_id, app, scan_timeout, scan_workers, resolve_dns, protocol),
            daemon=True,
        )
        thread.start()
        return run_id

    def start_subnet_scan(self, cidr: str, ports: List[int] = None,
                          profile_id: int = None, triggered_by: str = 'manual',
                          triggered_by_user: str = None, app=None,
                          timeout: int = None, max_workers: int = None,
                          resolve_dns: bool = False, protocol: str = 'auto') -> int:
        """Start async subnet scan. Returns scan_run_id."""
        network = ipaddress.ip_network(cidr, strict=False)
        host_count = network.num_addresses - 2 if network.num_addresses > 2 else network.num_addresses
        if host_count > _MAX_SCAN_HOSTS:
            raise ValueError(
                f"Subnet {cidr} expands to {host_count} hosts (max {_MAX_SCAN_HOSTS} per scan)"
            )
        targets = [str(ip) for ip in network.hosts()]
        return self.start_scan(targets, ports, profile_id, triggered_by,
                               triggered_by_user, app, timeout, max_workers, resolve_dns, protocol)

    def _execute_scan(self, run_id: int, jobs: List[Tuple[str, int]],
                      profile_id: int, app, timeout: int = 5,
                      max_workers: int = 20, resolve_dns: bool = False, protocol: str = 'auto'):
        """Background thread: scan all targets and save results."""
        try:
            if app:
                with app.app_context():
                    self._do_scan(run_id, jobs, profile_id, timeout, max_workers, resolve_dns, protocol)
            else:
                self._do_scan(run_id, jobs, profile_id, timeout, max_workers, resolve_dns, protocol)
        except Exception as e:
            logger.error(f"Scan run {run_id} failed: {e}", exc_info=True)
            try:
                if app:
                    with app.app_context():
                        self._fail_run(run_id, str(e))
                else:
                    self._fail_run(run_id, str(e))
            except Exception:
                pass
        finally:
            _scan_semaphore.release()

    def _do_scan(self, run_id: int, jobs: List[Tuple[str, int]], profile_id: int,
                 timeout: int = 5, max_workers: int = 20, resolve_dns: bool = False,
                 protocol: str = 'auto'):
        """Core scanning logic running in background."""
        from websocket.emitters import on_discovery_scan_complete, on_discovery_scan_started

        run = db.session.get(ScanRun, run_id)
        if not run:
            return

        profile_name = run.profile.name if run.profile else 'Ad-hoc scan'
        db.session.rollback()  # no connection kept while hosts are awaited
        on_discovery_scan_started(run_id, profile_name, len(jobs))
        logger.info(f"Discovery scan {run_id} started: {len(jobs)} targets (timeout={timeout}s, workers={max_workers}, rdns={resolve_dns})")

        now = utc_now()
        ledger = RunLedger(self, run_id, profile_id, now)
        progress = _Progress(run_id, ledger)

        def probe(host, port, *args, **options):
            try:
                return self.probe_tls(host, port, timeout, *args, **options)
            except Exception as e:
                # One host the probe failed on ends as an error of its own, not the scan's
                logger.error(f"Discovery probe of {host}:{port} failed: {e}", exc_info=True)
                return {'target': host, 'port': port, 'error': 'The check failed on this host', 'error_type': 'internal'}

        # Submit probes in a bounded window instead of all at once: queueing
        # every (host, port) up front keeps one Future per job alive for the
        # whole scan — ~65k live objects on the largest allowed scan (#293)
        sni_jobs = {}  # (host, port, sni) -> (default_fingerprint, protocol it was read with)
        checks = ((job, partial(probe, *job, resolve_dns, protocol=protocol)) for job in jobs)
        for _job, r in _windowed(checks, max_workers, ledger):
            ledger.add(r)
            _names_to_try(r, protocol, sni_jobs)
            progress.show(len(jobs))

        # SNI probing — re-probe IP targets with SAN hostnames to discover multi-cert proxies
        if sni_jobs:
            logger.info(f"SNI probing: {len(sni_jobs)} additional probes for scan {run_id}")
            total_with_sni = len(jobs) + len(sni_jobs)
            ledger.flush(total_targets=total_with_sni)
            checks = (((h, p, sni, seen), partial(probe, h, p, False, sni, protocol=used))
                      for (h, p, sni), (seen, used) in sni_jobs.items())
            for (h, p, sni, orig_fp), r in _windowed(checks, max_workers, ledger):
                if 'fingerprint_sha256' in r and r['fingerprint_sha256'] != orig_fp:
                    logger.info(f"SNI discovery: {h}:{p} SNI={sni} → different cert ({r['fingerprint_sha256'][:16]})")
                    ledger.add(r)
                    ledger.new += 1
                else:
                    ledger.scanned += 1
                progress.show(total_with_sni)

        ledger.flush(status='completed', completed_at=utc_now())
        found, errors_real, new_certs, changed_certs = ledger.found, ledger.errors, ledger.new, ledger.changed
        prune_host_results()

        expiring_certs, newly_expiring = self._expiring_in_window(profile_id)

        # Update profile last_scan_at + next_scan_at
        if profile_id:
            profile = db.session.get(ScanProfile, profile_id)
            if profile:
                profile.last_scan_at = now
                if profile.schedule_enabled:
                    profile.next_scan_at = now + timedelta(minutes=profile.schedule_interval_minutes)
                try:
                    db.session.commit()
                except Exception as _commit_err:
                    db.session.rollback()
                    logger.error(f"Commit failed in services/discovery/scanner.py:336: {_commit_err}", exc_info=True)
                    raise

        summary = {
            'status': 'completed',
            'total_targets': len(jobs),
            'certs_found': found,
            'new_certs': new_certs,
            'changed_certs': changed_certs,
            'expiring_certs': expiring_certs,
            'errors': errors_real,
        }
        on_discovery_scan_complete(run_id, summary)
        logger.info(f"Discovery scan {run_id} complete: {summary}")

        # Send email notifications if configured
        self._send_notifications(profile_id, summary, new_certs, changed_certs, newly_expiring)

    def _fail_run(self, run_id: int, error: str):
        """Mark a scan run as failed."""
        db.session.rollback()
        run = db.session.get(ScanRun, run_id)
        if run:
            run.status = 'failed'
            run.completed_at = utc_now()
            try:
                db.session.commit()
            except Exception as _commit_err:
                db.session.rollback()
                logger.error(f"Commit failed in services/discovery/scanner.py:378: {_commit_err}", exc_info=True)
                raise
            # A retry chain waits on scan_complete: a failed run ends with it too
            try:
                from websocket.emitters import on_discovery_scan_complete
                on_discovery_scan_complete(run_id, {'status': 'failed'})
            except Exception:
                logger.debug('scan_complete not sent for failed run %s', run_id, exc_info=True)
