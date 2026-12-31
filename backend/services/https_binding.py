"""HTTPS certificate binding (#303 M1).

Applying a managed certificate to HTTPS remembers its refid
(SystemConfig ``https_bound_certificate_refid``). When that certificate is
renewed (in-place since 2.214: the refid survives, the key may change), the
files are re-materialized and the TLS listener reloads (HA: a rolling restart),
so the web UI never serves a stale certificate again.
"""
import base64
import logging
import os
from pathlib import Path

from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

# boot_config reads them before the application exists
from boot_config import HTTPS_BOUND_KEY as BOUND_REFID_KEY, HTTPS_CHAIN_KEY as CHAIN_KEY  # noqa: E402


def _paths():
    data_dir = os.environ.get('DATA_DIR', '/opt/ucm/data')
    cert_path = Path(os.environ.get('HTTPS_CERT_PATH', f'{data_dir}/https_cert.pem'))
    key_path = Path(os.environ.get('HTTPS_KEY_PATH', f'{data_dir}/https_key.pem'))
    return cert_path, key_path


def _decode(value):
    if value.startswith('-----BEGIN'):
        return value
    try:
        return base64.b64decode(value).decode('utf-8')
    except Exception:
        return value


def with_ca_chain(cert, cert_text: str) -> str:
    """*cert_text* followed by the chain of the CA that issued *cert* (root included), as the CA serves it,
    and completed as an export is by the CAs and the trust store certificates UCM knows."""
    from models import CA
    from services.ca_service import CAService

    ca = CA.query.filter_by(refid=cert.caref).first() if cert.caref else None
    for chain_cert in CAService.get_ca_chain(ca.id) if ca else []:
        chain_str = chain_cert.decode('utf-8') if isinstance(chain_cert, bytes) else chain_cert
        if not cert_text.endswith('\n'):
            cert_text += '\n'
        cert_text += chain_str
    above = _known_above(cert_text)
    if above and not cert_text.endswith('\n'):
        cert_text += '\n'
    return cert_text + above


def _known_above(cert_text: str) -> str:
    """The PEM of the issuers UCM knows past the last certificate of *cert_text*; empty when it cannot tell."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    from api.v2.certificates.export import _resolve_issuer_cert
    from utils.delivered_chain import complete_chain
    try:
        leaf, *chain = x509.load_pem_x509_certificates(cert_text.encode())
        more = complete_chain(list(chain), leaf, _resolve_issuer_cert)[len(chain):]
        return ''.join(c.public_bytes(Encoding.PEM).decode() for c in more)
    except Exception as exc:  # noqa: BLE001  # the certificate is served with the chain it has
        logger.warning(f"HTTPS certificate chain not completed: {type(exc).__name__}")
        return ''


def https_key_pem(cert) -> str:
    """The certificate's private key as PEM text; raises ValueError when it cannot be read."""
    from boot_config import HttpsMaterialError, _key_text
    try:
        return _key_text(cert.prv, f"certificate {cert.id}")
    except HttpsMaterialError as e:
        raise ValueError(str(e)) from None


def materialize_https_cert(cert) -> str:
    """Write cert+key (+CA chain) to the HTTPS file pair and return the certificate text.

    A CA the TLS listener refuses is left out with those above it. Raises on failure, leaving both files as
    they were: HttpsNotLoadable when it refuses the certificate itself.
    """
    from boot_config import loadable_https_text, write_https_pair

    cert_path, key_path = _paths()
    key_data = https_key_pem(cert)
    full_cert, left_out = loadable_https_text(with_ca_chain(cert, _decode(cert.crt)), key_data)
    if left_out:
        logger.warning(f"HTTPS certificate {cert.refid}: {len(left_out)} CA certificate(s) of its chain are not "
                       "served, the TLS listener refuses them")
    write_https_pair(cert_path, key_path, full_cert, key_data,
                     backup_suffix=utc_now().strftime('%Y%m%d_%H%M%S'))
    return full_cert


def _set_config(key, value, description):
    from models import SystemConfig, db
    row = SystemConfig.query.filter_by(key=key).first()
    if not row:
        row = SystemConfig(key=key, description=description)
        db.session.add(row)
    row.value = value


def remember_chain(full_cert):
    """The certificate text every node writes at its next start (caller commits)."""
    _set_config(CHAIN_KEY, full_cert or '', 'HTTPS certificate chain written with the binding')


def get_bound_refid():
    from models import SystemConfig
    row = SystemConfig.query.filter_by(key=BOUND_REFID_KEY).first()
    return (row.value or '').strip() if row and row.value else ''


def set_bound_refid(refid, chain=None):
    """Bind *refid* (or nothing) with the certificate text written for it, and commit.

    A new binding replaces a regenerated or restored pair stored for the cluster.
    """
    from models import db
    from services import shared_files
    _set_config(BOUND_REFID_KEY, refid or '', 'Certificate bound to the HTTPS listener')
    remember_chain(chain if refid else '')
    if refid:
        shared_files.drop_file(shared_files.HTTPS_GENERATED)
        shared_files.drop_file(shared_files.HTTPS_RESTORED)
    # Any rebinding settles a renewal the binding could not follow
    from services.binding_attention import clear_https
    clear_https()
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.error("Failed to update HTTPS certificate binding", exc_info=True)
        raise


_SCAN_BATCH = 500


def backfill_legacy_https_binding():
    """Bind a managed certificate that was applied before bindings existed.

    Versions before 2.217 copied the selected certificate to the HTTPS files
    without remembering its refid. On the first boot after upgrading, compare
    the installed leaf certificate with locally managed certificates and store
    the unique match. Existing explicit bindings always win; ambiguous matches
    are left untouched rather than guessing which row should follow renewals.
    """
    try:
        existing = get_bound_refid()
    except Exception as exc:
        logger.warning("Could not read HTTPS certificate binding: %s", exc)
        return ''
    if existing:
        return existing

    cert_path, _key_path = _paths()
    if not cert_path.exists():
        return ''

    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from models import Certificate, db

        installed = x509.load_pem_x509_certificate(cert_path.read_bytes())
        installed_fingerprint = installed.fingerprint(hashes.SHA256())
        # Runs at every start without a binding: two columns, _SCAN_BATCH rows held at a time
        candidates = (
            db.session.query(Certificate.refid, Certificate.crt)
            .filter(Certificate.crt.isnot(None), Certificate.prv.isnot(None))
            .filter(Certificate.revoked.isnot(True), Certificate.archived.isnot(True))
            .order_by(Certificate.id)
            .yield_per(_SCAN_BATCH)
        )
        matches = []
        for refid, crt in candidates:
            try:
                managed = x509.load_pem_x509_certificate(_decode(crt).encode('utf-8'))
                if managed.fingerprint(hashes.SHA256()) == installed_fingerprint:
                    matches.append(refid)
            except Exception:
                continue

        if len(matches) == 1:
            set_bound_refid(matches[0])
            logger.info(
                "Detected legacy HTTPS certificate binding to managed certificate %s",
                matches[0],
            )
            return matches[0]
        if len(matches) > 1:
            logger.warning(
                "Could not backfill HTTPS certificate binding: installed certificate "
                "matches multiple managed rows"
            )
    except Exception as exc:
        logger.warning("Could not detect legacy HTTPS certificate binding: %s", exc)
    return ''


def backfill_chain():
    """A binding stored without its certificate text (before 3.0, or a renewal that could not
    store it) gets it now, so a node starting without the files writes the whole chain; a stored
    text the TLS listener refuses is replaced by what it loads."""
    from boot_config import _first_certificate, loadable_https_text
    from models import Certificate, SystemConfig, db
    refid = get_bound_refid()
    if not refid:
        return
    cert = Certificate.query.filter_by(refid=refid).first()
    if not cert or not cert.crt:
        return
    leaf = _decode(cert.crt)
    row = SystemConfig.query.filter_by(key=CHAIN_KEY).first()
    stored = row.value if row and row.value and _first_certificate(row.value) == _first_certificate(leaf) else None
    try:
        text = loadable_https_text(stored or with_ca_chain(cert, leaf), https_key_pem(cert))[0]
        if text == stored:
            return
        remember_chain(text)
        db.session.commit()
    except Exception as exc:  # another process of the cluster stored it first, or it cannot be served
        db.session.rollback()
        logger.warning(f"HTTPS certificate chain not stored: {type(exc).__name__}")


def on_certificate_renewed(event_type, payload, ca_refid, meta):
    """Event-bus subscriber: re-materialize the bound HTTPS certificate.

    Runs synchronously in the renewing request (bus contract): it writes the files,
    commits the chain on the caller's session (rolled back on any error, which is
    logged and never raised) and asks for the listener reload. Returns its
    ``(outcome, message)``, or None when nothing was written.
    """
    try:
        cert_info = (payload or {}).get('certificate') or {}
        refid = cert_info.get('refid')
        bound = get_bound_refid()
        if not bound or not refid or refid != bound:
            return None
        from models import Certificate
        cert = Certificate.query.filter_by(refid=refid).first()
        if not cert or not cert.crt or not cert.prv:
            logger.warning(
                "HTTPS-bound certificate %s renewed but unusable "
                "(missing cert or key). HTTPS files left untouched", refid)
            return None
        from boot_config import HttpsNotLoadable
        from models import db
        cert_id, label = cert.id, cert.descr or refid
        try:
            full_cert = materialize_https_cert(cert)
        except HttpsNotLoadable as exc:
            db.session.rollback()
            _tell_not_served(cert_id, refid, label, exc)
            return None
        remember_chain(full_cert)
        db.session.commit()
        outcome, message = restart_to_serve()
        from utils.listener_tls import FAILED
        if outcome == FAILED:
            logger.error(f"HTTPS certificate {refid} renewed but not served yet: {message}")
            details = ("HTTPS certificate re-materialized after renewal, not served yet: "
                       f"the TLS listener was not reloaded: {message}")
        else:
            logger.info(f"HTTPS-bound certificate {refid} renewed and re-materialized: {message}")
            details = 'HTTPS certificate re-materialized after renewal'
        from services.audit_service import AuditService
        AuditService.log_action(
            action='https_apply', resource_type='system',
            resource_id=str(cert_id), resource_name=label,
            details=details, success=outcome != FAILED,
        )
        return outcome, message
    except Exception as exc:  # never break the renewal itself
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass
        logger.error(f"HTTPS re-materialization after renewal failed: {exc}")
        return None


def _tell_not_served(cert_id, refid, label, reason):
    """A renewed certificate the TLS listener refuses: the files and the certificate served stay the previous ones."""
    from services.audit_service import AuditService
    from websocket.emitters import on_system_alert
    message = f"HTTPS certificate renewed but not served, the previous one stays in place: {reason}"
    logger.error(f"{message} (certificate {refid})")
    AuditService.log_action(action='https_apply', resource_type='system', resource_id=str(cert_id),
                            resource_name=label, details=message, success=False)
    on_system_alert('https_certificate', message, 'critical', {'certificate_id': cert_id})


def restart_to_serve():
    """``(outcome, message)`` once the HTTPS files changed (utils.listener_tls outcomes).

    Outside HA the gunicorn master reloads the listener; HA: a rolling restart, each node
    writes the files from the database as it starts.
    """
    from utils.listener_tls import serve_listener_change
    return serve_listener_change()


def apply_bound_now(refid):
    """Re-materialize *refid* now that the binding names it (same path as a renewal)."""
    return on_certificate_renewed('certificate.renewed', {'certificate': {'refid': refid}}, None, {})


def register_https_binding_subscriber(app):
    from services.events import event_bus
    if getattr(register_https_binding_subscriber, '_done', False):
        return
    event_bus.subscribe('certificate.renewed', on_certificate_renewed)
    with app.app_context():
        backfill_legacy_https_binding()
        try:
            backfill_chain()
        except Exception as exc:
            logger.warning(f"Could not check the stored HTTPS certificate chain: {exc}")
    register_https_binding_subscriber._done = True


def settle_restored_https():
    """Outside HA a restored pair is applied once, at the start after the restore.

    Dropped once this node's master has tried it: what is on disk is then the truth again,
    and a pair it could not write (read-only file, a mount) is reported once, not retried.
    Returns 'applied', 'not applied', 'pending' (the master has not tried it yet) or None.
    """
    import json
    from boot_config import HTTPS_RESTORED_ATTEMPT, _same_file, loadable_https_text, restored_pair_digest
    from config.settings import Config
    from models import db
    from services import shared_files
    from utils.ha import ha_enabled
    if ha_enabled():
        return None  # every node writes it at each start, like a regenerated pair
    try:
        stored = shared_files.read_file(shared_files.HTTPS_RESTORED)
    except ValueError as e:
        logger.error("HTTPS: the restored certificate cannot be read here (%s)", e)
        return None
    if stored is None:
        return None
    pair = json.loads(stored)
    if get_bound_refid():
        outcome = 'not applied'
        logger.info("HTTPS: the restored certificate gives way to the bound certificate")
    else:
        try:
            with open(Path(Config.DATA_DIR) / HTTPS_RESTORED_ATTEMPT, encoding='utf-8') as handle:
                attempt = json.load(handle)
        except (OSError, ValueError):
            attempt = None
        if not isinstance(attempt, dict) or \
                attempt.get('digest') != restored_pair_digest(pair['crt'], pair['key']):
            return 'pending'
        cert_path, key_path = Config.HTTPS_CERT_PATH, Config.HTTPS_KEY_PATH
        if attempt.get('error') is None and _same_file(cert_path, loadable_https_text(pair['crt'], pair['key'])[0]) \
                and _same_file(key_path, pair['key']):
            outcome = 'applied'
            logger.info("HTTPS: the restored certificate is in place in %s", cert_path)
        else:
            outcome = 'not applied'
            logger.error(
                "HTTPS: the restored certificate could not be written to %s (%s); the "
                "certificate on disk is kept and the restored one is not tried again",
                cert_path, attempt.get('error') or 'the file on disk differs')
    # Settled with the pair: a later restore of the same pair waits for its own attempt
    try:
        (Path(Config.DATA_DIR) / HTTPS_RESTORED_ATTEMPT).unlink(missing_ok=True)
    except OSError as e:
        logger.warning("HTTPS: the restored certificate attempt could not be removed (%s)", e)
    shared_files.drop_file(shared_files.HTTPS_RESTORED)
    db.session.commit()
    return outcome
