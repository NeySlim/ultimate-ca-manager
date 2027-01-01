"""Deploy hooks service (#299).

Certificates and CRLs bound to deploy targets are pushed over SFTP after
updates (and on demand), then the binding's optional reload command runs over SSH.
An HTTP target receives one request built from its body template instead.
Deliveries go through a durable queue drained by a scheduler task with
exponential backoff — the same model as webhook deliveries: the issuing
request is never blocked on the transport.
"""
import base64
import json
import logging
import posixpath
from datetime import datetime, timedelta
from functools import partial

from sqlalchemy import inspect

from models import (
    db, CA, Certificate, CRLMetadata, DeployTarget, DeployBinding,
    CRLDeployBinding, DeployDelivery,
)
from security.encryption import encrypt_text, decrypt_text
from services.cluster_maintenance import MaintenanceActive
from services.delivery_outcomes import DeliveryOutcomes, clock_from
from services.events import kept as kept_events
# next_attempt_at is due time and claim lease alike: one clock for every node
from services.scheduler_leader import cluster_utc_now
from utils.export_options import json_boolean
from utils.key_codec import load_pem_bytes
from utils.kept_keys import KeyKeptError, kept_message, key_kept
from utils.sqlite_wait import is_locked
from services.deploy import ssh as deploy_ssh
from services.deploy import http as deploy_http
from fips_mode import FipsRestricted
from services.deploy.limits import LEASE_SECONDS
from services.deploy.ssh import DeploySSHError
from services.deploy.http import DeployHTTPError

logger = logging.getLogger(__name__)

DEPLOY_EVENTS = ('certificate.issued', 'certificate.renewed')
CRL_DEPLOY_EVENT = 'crl.updated'

# File modes on the target: the key is operator-readable only.
MODE_PUBLIC = 0o644
MODE_PRIVATE = 0o600


def _safe_commit(context: str) -> bool:
    """Commit, or roll back and say so.

    It used to swallow the failure and return nothing, so a caller that
    committed the delivery and then recorded it announced a success for a
    record that had just been rolled back: the delivery read as still pending
    for a certificate already on the remote host, and the next pass pushed it
    again.
    """
    try:
        db.session.commit()
        return True
    except Exception as e:
        db.session.rollback()
        later = is_locked(e) or isinstance(e, MaintenanceActive)
        logger.log(logging.WARNING if later else logging.ERROR, f"Deploy commit failed ({context}): {e}")
        return False


class DeployService:

    DEFAULT_MAX_ATTEMPTS = 5
    _BACKOFF_BASE_SECONDS = 60
    _BACKOFF_CAP_SECONDS = 3600
    _CLAIM_LEASE_SECONDS = LEASE_SECONDS  # a push ends before: limits.PUSH_SECONDS
    # Pushed, not yet recorded: written before the next pass pushes anything
    _outcomes = DeliveryOutcomes(DeployDelivery, 'Deploy delivery')
    _given_up = []  # ids of the deliveries this process recorded as given up, not announced yet

    # ---------------------------------------------------------------- files

    @staticmethod
    def resolve_files(binding: DeployBinding, certificate: Certificate):
        """Build [(path, content_bytes, mode)] for a binding. Raises ValueError
        when the binding asks for material the certificate does not have."""
        if not certificate.crt:
            raise ValueError("Certificate has no certificate data to deploy")

        pem_data = base64.b64decode(certificate.crt).decode('utf-8')
        blocks = DeployService._split_pem(pem_data)
        if not blocks:
            raise ValueError("Certificate PEM could not be parsed")
        leaf_pem = blocks[0]

        files = []
        if binding.cert_path:
            files.append((binding.cert_path, leaf_pem.encode(), MODE_PUBLIC))
        if binding.key_path:
            kept = kept_message(certificate)
            if kept:
                raise ValueError(kept)
            if not certificate.prv:
                raise ValueError(
                    "Binding pushes the private key but UCM does not hold one "
                    "for this certificate (protocol-enrolled?)"
                )
            key_pem = load_pem_bytes(
                certificate.prv, context=f"certificate {certificate.id} deploy")
            files.append((binding.key_path, key_pem, MODE_PRIVATE))
        if binding.fullchain_path:
            chain_pem = DeployService._chain_pem(
                certificate, pem_data, include_root=bool(binding.include_root),
                variant=binding.chain_variant or 'auto')
            files.append((binding.fullchain_path, (leaf_pem + chain_pem).encode(), MODE_PUBLIC))
        if not files:
            raise ValueError("Binding has no destination path configured")
        return files

    @staticmethod
    def resolve_variables(binding: DeployBinding, certificate: Certificate, event: str = 'manual') -> dict:
        """Template values for an HTTP push. Raises ValueError when the
        certificate lacks what the target's template names."""
        if not certificate.crt:
            raise ValueError("Certificate has no certificate data to deploy")
        pem_data = base64.b64decode(certificate.crt).decode('utf-8')
        blocks = DeployService._split_pem(pem_data)
        if not blocks:
            raise ValueError("Certificate PEM could not be parsed")
        chain_pem = DeployService._chain_pem(
            certificate, pem_data, include_root=bool(binding.include_root),
            variant=binding.chain_variant or 'auto')
        key_pem = None
        target = binding.target
        # Left absent for a key that never leaves UCM: a template naming key_pem fails loudly
        if target and target.allow_private_key and certificate.prv and not key_kept(certificate):
            key_pem = load_pem_bytes(
                certificate.prv, context=f"certificate {certificate.id} deploy").decode()
        return deploy_http.certificate_variables(
            certificate, blocks[0], chain_pem, key_pem=key_pem, event=event)

    @staticmethod
    def _split_pem(pem_data: str):
        blocks, current, inside = [], [], False
        for line in pem_data.splitlines():
            if '-----BEGIN CERTIFICATE-----' in line:
                inside, current = True, [line]
            elif '-----END CERTIFICATE-----' in line and inside:
                current.append(line)
                blocks.append('\n'.join(current) + '\n')
                inside = False
            elif inside:
                current.append(line)
        return blocks

    @staticmethod
    def _chain_pem(certificate: Certificate, cert_pem: str,
                   include_root: bool = False, variant: str = 'auto', quiet: bool = False) -> str:
        """Issuing chain (excluding the leaf), reusing the export chain walker. ``quiet`` logs nothing."""
        from cryptography.hazmat.primitives import serialization
        from api.v2.certificates.export import _build_ca_chain
        from utils.ca_chain import ChainVariantError
        variant = DeployService.push_chain_variant(certificate, variant, quiet=quiet)
        try:
            chain = _build_ca_chain(
                certificate, cert_pem.encode(), include_root=include_root, variant=variant)
        except ChainVariantError:
            raise  # a binding naming a detached cross-certificate must fail, not push a short chain
        except Exception as e:
            if not quiet:
                logger.warning(f"Deploy: chain build failed for cert {certificate.id}: {e}")
            chain = []
        return ''.join(
            c.public_bytes(serialization.Encoding.PEM).decode() for c in chain)

    @staticmethod
    def _chain_told(binding, certificate) -> dict:
        """``{'chain_incomplete': ...}`` when the chain this push delivers lacks an issuer, else {}."""
        from api.v2.certificates import export
        from utils.ca_chain import ChainVariantError
        from utils.delivered_chain import not_built
        if certificate is None or not certificate.crt:
            return {}
        try:
            delivered = ({'chain_pem', 'fullchain_pem'} & deploy_http.template_names(binding.target)
                         if binding.target.is_http else binding.fullchain_path)
            if not delivered:
                return {}
        except ValueError:
            return {}  # the template: the push fails on it and says why
        try:
            variant = DeployService.push_chain_variant(certificate, binding.chain_variant or 'auto', quiet=True)
            gap = export.chain_and_gap(certificate, base64.b64decode(certificate.crt), variant=variant)[1]
        except ChainVariantError:
            return {}  # the push fails on it and says why
        except Exception as e:  # noqa: BLE001  # _chain_pem pushes the certificate alone then
            gap = not_built(certificate.issuer, e, logger)
        return {'chain_incomplete': gap.as_data()} if gap else {}

    @staticmethod
    def _latest_complete_crl(ca_id: int) -> CRLMetadata:
        crl = (CRLMetadata.query
               .filter_by(ca_id=ca_id, is_delta=False)
               .order_by(CRLMetadata.crl_number.desc(), CRLMetadata.id.desc())
               .first())
        if not crl:
            raise ValueError(f"CA {ca_id} has no complete CRL to deploy")
        return crl

    @staticmethod
    def _crl_ca_chain(ca: CA):
        """Yield the selected CA and its verified in-database issuers."""
        seen = set()
        current = ca
        while current and current.id not in seen:
            seen.add(current.id)
            yield current
            parent = current.issuing_ca()
            if not parent or parent.id == current.id:
                break
            current = parent

    @staticmethod
    def resolve_crl_files(binding: CRLDeployBinding):
        """Build the single CRL file requested by a CRL binding.

        PEM may contain the selected CA's CRL followed by issuer CRLs. DER is
        necessarily one CRL and therefore cannot include parents.
        """
        ca = binding.ca or db.session.get(CA, binding.ca_id)
        if not ca:
            raise ValueError("CA no longer exists")
        if binding.format == CRLDeployBinding.FORMAT_DER:
            if binding.include_parent_crls:
                raise ValueError("Parent CRLs can only be included in PEM format")
            crl = DeployService._latest_complete_crl(ca.id)
            if not crl.crl_der:
                raise ValueError(f"CA {ca.descr} has no DER CRL data")
            content = bytes(crl.crl_der)
        elif binding.format == CRLDeployBinding.FORMAT_PEM:
            cas = (DeployService._crl_ca_chain(ca)
                   if binding.include_parent_crls else (ca,))
            blocks = []
            for chain_ca in cas:
                crl = DeployService._latest_complete_crl(chain_ca.id)
                if not crl.crl_pem:
                    raise ValueError(f"CA {chain_ca.descr} has no PEM CRL data")
                blocks.append(crl.crl_pem.rstrip() + '\n')
            content = ''.join(blocks).encode()
        else:
            raise ValueError(f"Unsupported CRL format: {binding.format}")
        return [(binding.crl_path, content, MODE_PUBLIC)]

    # ------------------------------------------------------------- transport

    @staticmethod
    def execute_delivery(delivery: DeployDelivery, claimed: bool = False) -> bool:
        """Perform one push+reload. Returns True when the push happened and
        was recorded.

        The delivery and target rows are updated in place and committed here,
        before the audit entry that describes the push is written: that entry
        commits this session itself, so leaving the rows to the caller meant
        the audit decided whether a push that had already reached the remote
        host was recorded as having happened.

        Only the paths that reach the remote host commit. The three early
        returns above mark the delivery failed and hand it back to the caller
        to commit, as they always did: nothing has left this process yet, so
        there is no record that has to outlive the request.

        The row is committed first: its next_attempt_at names this attempt.
        *claimed*: by the scheduler's pass, whose next one can write an outcome
        the database does not take now.
        """
        now = cluster_utc_now()
        ended = clock_from(now)  # a retry waits from the end of the push
        lease = delivery.next_attempt_at
        binding_type = delivery.binding_type or DeployDelivery.BINDING_CERTIFICATE
        if binding_type not in (
                DeployDelivery.BINDING_CERTIFICATE, DeployDelivery.BINDING_CRL):
            delivery.status, delivery.failed_at = DeployDelivery.STATUS_FAILED, now
            delivery.last_error = f'Unknown binding type: {binding_type}'
            return False
        binding_model = (CRLDeployBinding
                         if binding_type == DeployDelivery.BINDING_CRL
                         else DeployBinding)
        binding = db.session.get(binding_model, delivery.binding_id)
        if not binding or not binding.enabled:
            delivery.status, delivery.failed_at = DeployDelivery.STATUS_FAILED, now
            delivery.last_error = 'Binding missing or disabled'
            return False
        target = binding.target
        if not target or not target.enabled:
            delivery.status, delivery.failed_at = DeployDelivery.STATUS_FAILED, now
            delivery.last_error = 'Target missing or disabled'
            return False
        certificate = None
        if binding_type == DeployDelivery.BINDING_CERTIFICATE:
            certificate = db.session.get(Certificate, binding.certificate_id)
            if not certificate:
                delivery.status, delivery.failed_at = DeployDelivery.STATUS_FAILED, now
                delivery.last_error = 'Certificate no longer exists'
                return False

        # Read before the push: the certificate this delivery carries, whatever a renewal writes meanwhile
        serial = certificate.serial_number if certificate is not None else None
        detail = DeployService._chain_told(binding, certificate)
        if target.is_http:
            if binding_type == DeployDelivery.BINDING_CRL:
                DeployService._settle_failure(
                    delivery, target, 'CRL deployment requires an SSH target', ended(), lease, claimed, permanent=True)
                return False
            try:
                variables = DeployService.resolve_variables(
                    binding, certificate, event=delivery.event_type or 'manual')
                detail.update(deploy_http.push(target, variables))
            except ValueError as e:
                DeployService._settle_failure(delivery, target, str(e), ended(), lease, claimed, permanent=True)
                return False
            except DeployHTTPError as e:
                DeployService._settle_failure(delivery, target, str(e), ended(), lease, claimed, detail=detail)
                return False
            except Exception as e:
                logger.error(f"Deploy delivery {delivery.id} unexpected failure: {e}", exc_info=True)
                DeployService._settle_failure(delivery, target, 'Internal deploy error', ended(), lease, claimed, detail=detail)
                return False
            if serial:
                detail['serial_number'] = serial
            return DeployService._settle_success(delivery, target, binding_type, binding,
                                                 certificate, detail, ended(), lease, claimed)

        try:
            files = (DeployService.resolve_crl_files(binding)
                     if binding_type == DeployDelivery.BINDING_CRL
                     else DeployService.resolve_files(binding, certificate))
        except ValueError as e:
            DeployService._settle_failure(delivery, target, str(e), ended(), lease, claimed, permanent=True)
            return False

        client = None
        clock = deploy_ssh.PushClock()
        try:
            private_key = decrypt_text(target.private_key)
            client, learned = clock.connect(
                target.host, target.port, target.username, private_key, target.host_key)
            if learned:
                target.host_key = learned
                logger.info(f"Deploy target '{target.name}': pinned host key on first connect")
            with clock.step(client, 'The SFTP transfer'):
                deploy_ssh.push_files(client, files)
            detail['pushed'] = [path for path, _, _ in files]
            if serial:
                detail['serial_number'] = serial
            if binding.reload_command:
                with clock.step(client, 'The reload command'):
                    exit_status, stderr_tail = deploy_ssh.run_command(
                        client, binding.reload_command)
                    detail['reload_exit'] = exit_status  # -1 when the connection was cut
                    if stderr_tail:
                        detail['reload_stderr'] = stderr_tail[:1024]
                    if exit_status != 0:
                        raise DeploySSHError(
                            f"Reload command exited {exit_status}"
                            + (f": {stderr_tail[:300]}" if stderr_tail else ''))
        except deploy_ssh.HostKeyMismatch as e:
            DeployService._settle_failure(delivery, target, str(e), ended(), lease, claimed, detail=detail)
            return False
        except DeploySSHError as e:
            DeployService._settle_failure(delivery, target, str(e), ended(), lease, claimed, detail=detail)
            return False
        except FipsRestricted as e:
            DeployService._settle_failure(delivery, target, str(e), ended(), lease, claimed, permanent=True, detail=detail)
            return False
        except Exception as e:
            logger.error(f"Deploy delivery {delivery.id} unexpected failure: {e}", exc_info=True)
            DeployService._settle_failure(delivery, target, 'Internal deploy error', ended(), lease, claimed, detail=detail)
            return False
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
        return DeployService._settle_success(delivery, target, binding_type, binding,
                                             certificate, detail, ended(), lease, claimed)

    @staticmethod
    def _record(delivery, target, write, audit, lease, claimed) -> bool:
        """Commit ``write(row, target)``, then call ``audit(recorded)``: the audit entry commits this session
        itself, or rolls it back. An attempt whose lease is no longer the row's writes nothing."""
        target_id = target.id
        learned = target.host_key if inspect(target).attrs.host_key.history.has_changes() else None

        def apply(row):
            current = db.session.get(DeployTarget, target_id)
            if current is not None and learned and not current.host_key:
                current.host_key = learned
            write(row, current)
        return DeployService._outcomes.settle(delivery.id, lease, apply, audit, keep=claimed)

    @staticmethod
    def _write_success(row, target, detail, now):
        row.status, row.delivered_at, row.last_error = DeployDelivery.STATUS_DELIVERED, now, None
        row.detail = json.dumps(detail)
        if target is not None:
            target.last_success_at, target.failure_count = now, 0

    @staticmethod
    def _write_failure(row, target, error, given_up, detail, now):
        row.last_error = error
        if detail:
            row.detail = json.dumps(detail)
        if given_up:
            row.status, row.failed_at = DeployDelivery.STATUS_FAILED, now
        else:
            row.next_attempt_at = now + timedelta(seconds=DeployService._backoff_seconds(row.attempts))
        if target is not None:
            target.last_failure_at, target.failure_count = now, (target.failure_count or 0) + 1

    @staticmethod
    def _audit_push(recorded, entry, details, lost, pushed):
        """The entry of one push; *lost* is what follows when its record could not be saved."""
        from services.audit_service import AuditService
        AuditService.log_action(action='deploy_push', resource_type='deploy_target', **entry,
                                details=details if recorded else f'{details}; {lost}', success=pushed and recorded)

    @staticmethod
    def _entry(delivery, target) -> dict:
        """Read now: the entry may be written at a later pass."""
        return {'resource_id': str(target.id), 'resource_name': target.name,
                'username': delivery.triggered_by or 'system'}

    @staticmethod
    def _settle_success(delivery, target, binding_type, binding, certificate, detail, now, lease, claimed) -> bool:
        details = (
            ((f"Deployed CRL for {binding.ca.descr}" if binding_type == DeployDelivery.BINDING_CRL
              else f"Deployed certificate {certificate.descr or certificate.refid}") + ' ')
            + f"to {target.name} ("
            + (f"HTTP {detail.get('status')} {detail.get('method')} {detail.get('url')}"
               if target.is_http else ', '.join(detail.get('pushed', [])))
            + ')'
            + (f", reload exit {detail.get('reload_exit')}" if 'reload_exit' in detail else '')
            + ('' if 'chain_incomplete' not in detail else
               ', its chain could not be built' if detail['chain_incomplete']['position'] == 'not-built' else
               f", chain incomplete: issuer {detail['chain_incomplete']['missing_issuer']} not in UCM")
        )
        return DeployService._record(
            delivery, target, partial(DeployService._write_success, detail=detail, now=now),
            partial(DeployService._audit_push, entry=DeployService._entry(delivery, target), details=details, pushed=True,
                    lost='the delivery record could not be saved, so this push will be attempted again'), lease, claimed)

    @staticmethod
    def _settle_failure(delivery, target, error, now, lease, claimed, permanent=False, detail=None):
        given_up = permanent or delivery.attempts >= (delivery.max_attempts or DeployService.DEFAULT_MAX_ATTEMPTS)
        DeployService._record(
            delivery, target,
            partial(DeployService._write_failure, error=error, given_up=given_up, detail=detail, now=now),
            partial(DeployService._after_failure, tell=delivery.id if given_up and claimed else None,
                    audit=partial(DeployService._audit_push, entry=DeployService._entry(delivery, target), pushed=False,
                                  details=f"Deploy attempt {delivery.attempts} failed: {error}",
                                  lost='the attempt itself could not be saved, so the backoff will not hold')),
            lease, claimed)

    @staticmethod
    def _after_failure(recorded, tell, audit):
        """*tell*: the delivery to announce as given up, by the process that recorded it and no other."""
        if recorded and tell is not None:
            DeployService._given_up.append(tell)
        audit(recorded)

    @staticmethod
    def _backoff_seconds(attempts: int) -> int:
        return min(DeployService._BACKOFF_BASE_SECONDS * (2 ** max(attempts - 1, 0)),
                   DeployService._BACKOFF_CAP_SECONDS)

    # ----------------------------------------------------------------- queue

    @staticmethod
    def enqueue_for_event(event_type: str, payload: dict, ca_refid: str = None, meta: dict = None):
        """Bus subscriber: queue one delivery per enabled binding of the cert."""
        if event_type not in DEPLOY_EVENTS:
            return
        cert_id = ((payload or {}).get('certificate') or {}).get('id')
        if not cert_id:
            return
        kept_events.queue(DeployService._QUEUE, DeployService._write_deliveries, {
            'event_type': event_type, 'certificate_id': cert_id,
            'actor': (meta or {}).get('actor') or 'system'})

    _QUEUE = 'deploy'

    @staticmethod
    def _made_since(binding, instant):
        return binding.created_at is not None and binding.created_at > instant

    @staticmethod
    def _write_deliveries(event, again):
        """The pending rows of *event*; the caller commits. *again*: an earlier try may have left them, and
        a binding made since the event had its own first push."""
        if event['event_type'] == CRL_DEPLOY_EVENT:
            return DeployService._write_crl_deliveries(event, again)
        now = datetime.fromisoformat(event['at'])
        bindings = (DeployBinding.query
                    .filter_by(certificate_id=event['certificate_id'], enabled=True)
                    .join(DeployTarget)
                    .filter(DeployTarget.enabled == True)  # noqa: E712
                    .all())
        queued = 0
        for binding in bindings:
            told = {'binding_id': binding.id, 'binding_type': DeployDelivery.BINDING_CERTIFICATE,
                    'event_type': event['event_type'], 'created_at': now}
            if again and (DeployService._made_since(binding, now) or DeployDelivery.query.filter_by(**told).first()):
                continue
            db.session.add(DeployDelivery(
                **told,
                status=DeployDelivery.STATUS_PENDING,
                next_attempt_at=now,
                max_attempts=DeployService.DEFAULT_MAX_ATTEMPTS,
                triggered_by=event['actor'],
            ))
            queued += 1
        if queued:
            logger.info(f"Deploy: {queued} delivery(ies) for cert {event['certificate_id']} ({event['event_type']})")
        return queued

    @staticmethod
    def _ca_chain_contains(ca: CA, ancestor_id: int) -> bool:
        return any(item.id == ancestor_id for item in DeployService._crl_ca_chain(ca))

    @staticmethod
    def enqueue_crl_for_event(event_type: str, payload: dict,
                              ca_refid: str = None, meta: dict = None):
        """Queue CRL pushes after a complete CRL has been persisted.

        A parent CRL update also refreshes descendant PEM bundles that include
        issuer CRLs. Pending work is coalesced because delivery always resolves
        the newest stored CRL at execution time.
        """
        if event_type != CRL_DEPLOY_EVENT:
            return
        ca_id = ((payload or {}).get('crl') or {}).get('ca_id')
        if not ca_id:
            return
        kept_events.queue(DeployService._QUEUE, DeployService._write_deliveries, {
            'event_type': event_type, 'ca_id': ca_id,
            'actor': (meta or {}).get('actor') or 'system'})

    @staticmethod
    def _write_crl_deliveries(event, again):
        """The event's instant dates the row it adds or takes over: that is how a second try knows it."""
        ca_id, actor = event['ca_id'], event['actor']
        candidates = (CRLDeployBinding.query
                      .filter_by(enabled=True)
                      .join(DeployTarget)
                      .filter(DeployTarget.enabled == True)  # noqa: E712
                      .all())
        bindings = [
            b for b in candidates
            if b.ca_id == ca_id or (
                b.include_parent_crls and b.ca
                and DeployService._ca_chain_contains(b.ca, ca_id))
        ]
        now = datetime.fromisoformat(event['at'])
        queued = 0
        for binding in bindings:
            if again and (DeployService._made_since(binding, now) or DeployDelivery.query.filter_by(
                    binding_id=binding.id, binding_type=DeployDelivery.BINDING_CRL, created_at=now).first()):
                continue
            pending = DeployDelivery.query.filter_by(
                binding_id=binding.id,
                binding_type=DeployDelivery.BINDING_CRL,
                status=DeployDelivery.STATUS_PENDING,
            ).first()
            if pending:
                pending.event_type = CRL_DEPLOY_EVENT
                pending.created_at = pending.next_attempt_at = now
                pending.triggered_by = actor
                pending.attempts = 0
                pending.max_attempts = DeployService.DEFAULT_MAX_ATTEMPTS  # a push asked for now has only one
                pending.last_error = None
                continue
            db.session.add(DeployDelivery(
                binding_id=binding.id,
                binding_type=DeployDelivery.BINDING_CRL,
                event_type=CRL_DEPLOY_EVENT,
                status=DeployDelivery.STATUS_PENDING,
                created_at=now,
                next_attempt_at=now,
                max_attempts=DeployService.DEFAULT_MAX_ATTEMPTS,
                triggered_by=actor,
            ))
            queued += 1
        if bindings:
            logger.info(f"Deploy: {queued} CRL delivery(ies) after CA {ca_id} update")
        return len(bindings)

    @staticmethod
    def process_pending_deliveries(limit: int = 20) -> dict:
        """Scheduler task: run due pending deliveries with backoff.
        Raises, nothing pushed, while the database is busy with another write."""
        from services.deploy.failures import announce
        DeployService._outcomes.flush()
        kept_events.replay(DeployService._QUEUE, DeployService._write_deliveries)
        now = cluster_utc_now()
        result = {'attempted': 0, 'delivered': 0, 'retry': 0, 'failed': 0}
        try:
            due = (DeployDelivery.query
                   .filter(DeployDelivery.status == DeployDelivery.STATUS_PENDING,
                           DeployDelivery.next_attempt_at <= now)
                   .order_by(DeployDelivery.next_attempt_at.asc())
                   .limit(limit).all())
        except Exception as e:
            if is_locked(e):
                raise
            logger.error(f"Deploy delivery query failed: {e}")
            return result

        for d in due:
            # Atomic claim, as webhook deliveries: one sender per attempt.
            from sqlalchemy import update as _sa_update
            claimed = db.session.execute(
                _sa_update(DeployDelivery)
                .where(DeployDelivery.id == d.id,
                       DeployDelivery.status == DeployDelivery.STATUS_PENDING,
                       DeployDelivery.next_attempt_at <= now)
                .values(attempts=(DeployDelivery.attempts + 1),
                        next_attempt_at=DeployService._lease_end())
            ).rowcount
            db.session.commit()
            if not claimed:
                continue
            db.session.refresh(d)

            result['attempted'] += 1
            ok = DeployService.execute_delivery(d, claimed=True)
            if ok:
                result['delivered'] += 1
            elif d.status == DeployDelivery.STATUS_FAILED:
                result['failed'] += 1
            else:
                result['retry'] += 1
            _safe_commit('process_pending')
        # Kept when the pass stops on a busy database: told at the end of the next one
        if DeployService._given_up:
            told, DeployService._given_up[:] = list(DeployService._given_up), []
            announce(told)
        if result['attempted']:
            logger.info(f"Deploy deliveries processed: {result}")
        return result

    # --------------------------------------------------------------- targets

    @staticmethod
    def validate_target_input(data: dict, partial: bool = False) -> dict:
        """Validate/normalize SSH target fields. Raises ValueError."""
        out = {}
        if not partial or 'name' in data:
            name = str(data.get('name') or '').strip()
            if not name or len(name) > 120:
                raise ValueError('name is required (max 120 chars)')
            out['name'] = name
        if not partial or 'host' in data:
            host = str(data.get('host') or '').strip()
            if not host or len(host) > 255 or any(c.isspace() for c in host):
                raise ValueError('host is required (hostname or IP, max 255 chars)')
            out['host'] = host
        if 'port' in data and data.get('port') not in (None, ''):
            try:
                port = int(data['port'])
            except (TypeError, ValueError):
                raise ValueError('port must be an integer')
            if port < 1 or port > 65535:
                raise ValueError('port must be between 1 and 65535')
            out['port'] = port
        if not partial or 'username' in data:
            username = str(data.get('username') or '').strip()
            if not username or len(username) > 120:
                raise ValueError('username is required (max 120 chars)')
            out['username'] = username
        if 'enabled' in data:
            out['enabled'] = bool(data['enabled'])
        return out

    @staticmethod
    def validate_http_target_input(data: dict, current: DeployTarget = None) -> dict:
        """Validate/normalize HTTP target fields; *current* supplies what a
        partial update leaves unchanged, so the whole is checked together."""
        out = {}
        partial = current is not None
        if not partial or 'name' in data:
            name = str(data.get('name') or '').strip()
            if not name or len(name) > 120:
                raise ValueError('name is required (max 120 chars)')
            out['name'] = name
        if 'enabled' in data:
            out['enabled'] = bool(data['enabled'])
        if 'allow_private_key' in data:
            out['allow_private_key'] = json_boolean(data, 'allow_private_key')
        allow_key = out.get('allow_private_key', bool(current.allow_private_key) if current else False)
        if not partial or 'url' in data:
            out['url'] = deploy_http.validate_url(data.get('url'), allow_key)
        elif 'allow_private_key' in out:
            deploy_http.validate_url(current.url, allow_key)
        if not partial or 'http_method' in data:
            method = str(data.get('http_method') or 'POST').strip().upper()
            if method not in DeployTarget.HTTP_METHODS:
                raise ValueError('http_method must be POST, PUT or PATCH')
            out['http_method'] = method
        if 'http_headers' in data and data['http_headers'] not in (None, ''):
            out['http_headers'] = deploy_http.store_headers(deploy_http.parse_headers(data['http_headers']))
        elif not partial:
            out['http_headers'] = None
        if not partial or 'body_template' in data:
            template = str(data.get('body_template') or '')
            if not template.strip():
                raise ValueError('body_template is required')
            out['body_template'] = template
        if not partial or 'tls_ca_pem' in data:
            out['tls_ca_pem'] = deploy_http.validate_ca_pem(data.get('tls_ca_pem')) or None
        headers = deploy_http.load_headers(
            out['http_headers'] if 'http_headers' in out else (current.http_headers if current else None))
        template = out.get('body_template', current.body_template if current else '')
        deploy_http.validate_template(template, headers, allow_key)
        template_changed = current is not None and (
            template != current.body_template or out.get('url', current.url) != current.url)
        if current and template_changed and 'key_pem' in {n for n, _ in deploy_http.template_variables(template)}:
            # Bindings are checked when made, and again when the template
            # changes; other edits must stay possible on a keyless binding.
            keyless = [b.certificate.descr or b.certificate.refid for b in current.bindings
                       if b.certificate and not b.certificate.prv]
            if keyless:
                raise ValueError("The body template would send the private key, but UCM holds "
                                 f"no private key for a bound certificate: {', '.join(keyless[:3])}")
        host, port = deploy_http.url_host_port(out.get('url', current.url if current else ''))
        out['host'], out['port'] = host, port
        return out

    @staticmethod
    def validate_http_binding(target: DeployTarget, certificate: Certificate, fields: dict) -> None:
        """A binding on an HTTP target carries no paths or reload command, and
        the template may only name key_pem when UCM holds the key."""
        for field in ('cert_path', 'key_path', 'fullchain_path', 'reload_command'):
            if fields.get(field):
                raise ValueError(f'{field} does not apply to an HTTP target')
        if 'key_pem' in deploy_http.template_names(target) and not certificate.prv:
            raise ValueError("This certificate has no private key in UCM, "
                             "but the target's body template sends one")
        kept = kept_message(certificate) if 'key_pem' in deploy_http.template_names(target) else None
        if kept:
            raise KeyKeptError(kept)

    @staticmethod
    def create_target(data: dict, username: str) -> DeployTarget:
        kind = str(data.get('kind') or DeployTarget.KIND_SSH).strip().lower()
        if kind not in DeployTarget.KINDS:
            raise ValueError('kind must be ssh or http')
        if kind == DeployTarget.KIND_HTTP:
            fields = DeployService.validate_http_target_input(data)
            target = DeployTarget(kind=kind, username='', private_key='',
                                  created_by=username, **fields)
            db.session.add(target)
            return target
        fields = DeployService.validate_target_input(data)
        provided_key = str(data.get('private_key') or '').strip()
        if provided_key:
            deploy_ssh.load_private_key(provided_key)  # validate before storing
            private_key = provided_key
            public_key = deploy_ssh.public_key_from_private(provided_key)
        else:
            private_key, public_key = deploy_ssh.generate_keypair()
            from cryptography.hazmat.primitives.serialization import load_ssh_public_key
            from models.generated_key import remember_generated_key
            remember_generated_key(load_ssh_public_key(public_key.encode()))  # BR 6.1.1.3

        target = DeployTarget(
            **fields,
            private_key=encrypt_text(private_key),
            public_key=public_key,
            created_by=username,
        )
        db.session.add(target)
        return target

    @staticmethod
    def update_target(target: DeployTarget, data: dict) -> DeployTarget:
        if 'kind' in data and str(data['kind']).strip().lower() != (target.kind or DeployTarget.KIND_SSH):
            raise ValueError('kind cannot be changed: create another target')
        if target.is_http:
            for key, value in DeployService.validate_http_target_input(data, current=target).items():
                setattr(target, key, value)
            return target
        fields = DeployService.validate_target_input(data, partial=True)
        host_changed = ('host' in fields and fields['host'] != target.host) or \
                       ('port' in fields and fields['port'] != target.port)
        for key, value in fields.items():
            setattr(target, key, value)
        provided_key = str(data.get('private_key') or '').strip()
        if provided_key:
            deploy_ssh.load_private_key(provided_key)
            target.private_key = encrypt_text(provided_key)
            target.public_key = deploy_ssh.public_key_from_private(provided_key)
        # A different endpoint presents a different host key — re-pin (TOFU).
        if host_changed or data.get('reset_host_key'):
            target.host_key = None
        return target

    @staticmethod
    def test_target(target: DeployTarget) -> dict:
        """Connect + authenticate + open SFTP without writing anything.
        Pins the host key on a first successful connect. An HTTP target is
        probed with a HEAD instead."""
        if target.is_http:
            return deploy_http.probe(target)
        private_key = decrypt_text(target.private_key)
        clock = deploy_ssh.PushClock()  # a test ends when a push would
        client, learned = clock.connect(
            target.host, target.port, target.username, private_key, target.host_key)
        try:
            with clock.step(client, 'The SFTP session'):
                deploy_ssh.open_sftp(client).close()
        finally:
            client.close()
        if learned:
            target.host_key = learned
        return {
            'host_key_fingerprint': target.host_key_fingerprint(),
            'host_key_pinned_now': bool(learned),
        }

    # -------------------------------------------------------------- bindings

    @staticmethod
    def validate_binding_paths(data: dict, partial: bool = False) -> dict:
        out = {}
        for field in ('cert_path', 'key_path', 'fullchain_path'):
            if partial and field not in data:
                continue
            value = str(data.get(field) or '').strip()
            if value:
                if not posixpath.isabs(value) or len(value) > 512:
                    raise ValueError(f'{field} must be an absolute path (max 512 chars)')
                if value.endswith('/'):
                    raise ValueError(f'{field} must be a file path, not a directory')
            out[field] = value or None
        if 'enabled' in data:
            out['enabled'] = bool(data['enabled'])
        if 'include_root' in data:
            out['include_root'] = json_boolean(data, 'include_root')
        if 'chain_variant' in data:
            out['chain_variant'] = data['chain_variant'] or 'auto'
        DeployService._validate_reload_command(data, out, partial)
        return out

    @staticmethod
    def check_chain_variant(certificate: Certificate, variant: str):
        """ValueError unless *variant* is one the chain of *certificate* can present now (a binding never pushes
        a revoked, expired or not yet valid cross-certificate)."""
        from models import CA
        from utils.ca_chain import ChainVariantError, chain_variants, variant_ids
        start = CA.query.filter_by(refid=certificate.caref).first() if certificate.caref else None
        if variant not in variant_ids(start):
            raise ChainVariantError(f'Chain variant {variant} is not part of the chain of this certificate')
        if any(v['id'] == variant and not v['servable'] for v in chain_variants(start)):
            raise ChainVariantError(f'Chain variant {variant} is revoked, expired or not yet valid')

    @staticmethod
    def push_chain_variant(certificate: Certificate, variant: str, quiet: bool = False) -> str:
        """The variant a push uses: a revoked, expired or not yet valid cross-certificate falls back to auto."""
        from models import CA
        from models.ca_cross_certificate import CACrossCertificate
        from utils.ca_chain import ChainVariantError, parse_variant, variant_ids
        start = CA.query.filter_by(refid=certificate.caref).first() if certificate.caref else None
        if variant not in variant_ids(start):
            raise ChainVariantError(f'Chain variant {variant} is not part of the chain of this certificate')
        wanted = parse_variant(variant)
        if isinstance(wanted, tuple):
            row = db.session.get(CACrossCertificate, wanted[1])
            if row is not None and (row.revoked or not row.servable):
                if not quiet:
                    logger.warning(f'Deploy: {variant} is revoked or outside its validity period, using the auto chain')
                return 'auto'
        return variant

    @staticmethod
    def validate_crl_binding(data: dict, partial: bool = False) -> dict:
        out = {}
        if not partial or 'crl_path' in data:
            path = str(data.get('crl_path') or '').strip()
            if not path or not posixpath.isabs(path) or len(path) > 512:
                raise ValueError('crl_path must be an absolute file path (max 512 chars)')
            if path.endswith('/'):
                raise ValueError('crl_path must be a file path, not a directory')
            out['crl_path'] = path
        if not partial or 'format' in data:
            crl_format = str(data.get('format') or 'pem').strip().lower()
            if crl_format not in (CRLDeployBinding.FORMAT_PEM, CRLDeployBinding.FORMAT_DER):
                raise ValueError('format must be pem or der')
            out['format'] = crl_format
        if 'include_parent_crls' in data:
            out['include_parent_crls'] = json_boolean(data, 'include_parent_crls')
        if 'enabled' in data:
            out['enabled'] = bool(data['enabled'])
        DeployService._validate_reload_command(data, out, partial)
        final_format = out.get('format', data.get('current_format'))
        final_include = out.get('include_parent_crls', data.get('current_include_parent_crls', False))
        if final_format == CRLDeployBinding.FORMAT_DER and final_include:
            raise ValueError('include_parent_crls requires PEM format')
        return out

    @staticmethod
    def _validate_reload_command(data: dict, out: dict, partial: bool = False):
        if partial and 'reload_command' not in data:
            return
        command = str(data.get('reload_command') or '').strip()
        if len(command) > 512:
            raise ValueError('reload_command is too long (max 512 chars)')
        out['reload_command'] = command or None

    @staticmethod
    def ensure_distinct_paths(cert_path, key_path, fullchain_path):
        """Two files pushed to the same path silently overwrite each other —
        the last write wins and the delivery still reports success. Refuse."""
        paths = [posixpath.normpath(p) for p in (cert_path, key_path, fullchain_path) if p]
        if len(paths) != len(set(paths)):
            raise ValueError(
                'cert_path, key_path and fullchain_path must be distinct files')

    @staticmethod
    def enqueue_initial_push(binding: DeployBinding, actor: str = 'system'):
        """Queue the first push right after a binding is created (#299 review
        F-07): a binding can only be attached to an already-issued certificate,
        so the certificate.issued event can never match a fresh binding —
        without this, the first deployment always required a manual push."""
        if not binding.enabled or not binding.target or not binding.target.enabled:
            return None
        delivery = DeployDelivery(
            binding_id=binding.id,
            event_type='initial',
            status=DeployDelivery.STATUS_PENDING,
            next_attempt_at=cluster_utc_now(),
            max_attempts=DeployService.DEFAULT_MAX_ATTEMPTS,
            triggered_by=actor,
        )
        db.session.add(delivery)
        return delivery

    @staticmethod
    def enqueue_initial_crl_push(binding: CRLDeployBinding, actor: str = 'system'):
        if not binding.enabled or not binding.target or not binding.target.enabled:
            return None
        delivery = DeployDelivery(
            binding_id=binding.id,
            binding_type=DeployDelivery.BINDING_CRL,
            event_type='initial',
            status=DeployDelivery.STATUS_PENDING,
            next_attempt_at=cluster_utc_now(),
            max_attempts=DeployService.DEFAULT_MAX_ATTEMPTS,
            triggered_by=actor,
        )
        db.session.add(delivery)
        return delivery

    @staticmethod
    def enqueue_binding_update(binding, binding_type: str, actor: str = 'system'):
        """Make a saved binding change take effect without waiting for the
        previous retry backoff or another certificate/CRL event.

        A pending delivery is coalesced and made due immediately. Completed
        or exhausted history stays immutable; in that case a new delivery is
        appended. The caller commits this together with the binding update.
        """
        if binding_type not in (
                DeployDelivery.BINDING_CERTIFICATE, DeployDelivery.BINDING_CRL):
            raise ValueError(f'Unknown binding type: {binding_type}')
        if not binding.enabled or not binding.target or not binding.target.enabled:
            return None

        now = cluster_utc_now()
        pending = DeployDelivery.query.filter_by(
            binding_id=binding.id,
            binding_type=binding_type,
            status=DeployDelivery.STATUS_PENDING,
        ).first()
        if pending:
            pending.event_type = 'binding.updated'
            pending.attempts = 0
            pending.max_attempts = DeployService.DEFAULT_MAX_ATTEMPTS
            pending.next_attempt_at = now
            pending.last_error = None
            pending.detail = None
            pending.triggered_by = actor
            pending.delivered_at = None
            return pending

        delivery = DeployDelivery(
            binding_id=binding.id,
            binding_type=binding_type,
            event_type='binding.updated',
            status=DeployDelivery.STATUS_PENDING,
            attempts=0,
            max_attempts=DeployService.DEFAULT_MAX_ATTEMPTS,
            next_attempt_at=now,
            triggered_by=actor,
        )
        db.session.add(delivery)
        return delivery

    @staticmethod
    def _lease_end():
        """The end of a lease that starts now: written on the row, it names the attempt."""
        return cluster_utc_now() + timedelta(seconds=DeployService._CLAIM_LEASE_SECONDS)

    @staticmethod
    def lease_now(delivery):
        """Give this request the first attempt of *delivery*. The caller commits, then calls ``push_now``: the
        push holds no write lock, and the scheduler makes it if this process stops."""
        delivery.attempts = 1
        delivery.next_attempt_at = DeployService._lease_end()

    @staticmethod
    def push_now(delivery) -> bool:
        """Make the attempt leased by ``lease_now``. A failure of a delivery with attempts left stays
        pending: the scheduler makes the next ones."""
        done = DeployService.execute_delivery(delivery)
        _safe_commit('push now')
        return done

    # -------------------------------------------------------------- scheduler

    @staticmethod
    def register(scheduler) -> None:
        """The task that drains the queue. In HA a new leader tells nothing of a former leadership of its own:
        what it had not announced may have been deployed since."""
        scheduler.register_task(
            name="deploy_delivery",
            func=DeployService.process_pending_deliveries,
            interval=30,  # Drain pending certificate deployments every 30s
            description="Push queued certificate deployments over SSH with retry/backoff"
        )
        scheduler.on_leadership(lambda: DeployService._given_up.clear())


def _register_bus_subscriber():
    from services.events import event_bus
    if getattr(_register_bus_subscriber, '_done', False):
        return
    for event in DEPLOY_EVENTS:
        event_bus.subscribe(event, DeployService.enqueue_for_event)
    event_bus.subscribe(CRL_DEPLOY_EVENT, DeployService.enqueue_crl_for_event)
    _register_bus_subscriber._done = True
    logger.info("Registered deploy-hook event-bus subscriber")
