"""
System HTTPS Operations
"""

from . import bp
import base64
from flask import request, current_app, Response
from auth.unified import require_auth
from utils.ha import ha_enabled
from services.https_binding import restart_to_serve
from utils.response import success_response, error_response
from models import Certificate, db, SystemConfig
from services.audit_service import AuditService
from pathlib import Path
import os
from datetime import datetime, timezone
import logging
from utils.datetime_utils import to_naive_utc, utc_now, utc_isoformat
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from utils import key_algorithms
from utils.dn_parse import most_specific_common_name
from utils.issuance_defaults import BASELINE_ISSUE_KEY
from utils.key_codec import private_key_to_pem

logger = logging.getLogger(__name__)


def _actor():
    from flask import g
    user = getattr(g, 'current_user', None)
    return getattr(user, 'username', None)


def _https_attention():
    """The renewed certificate the HTTPS binding could not follow (no key in UCM), or None."""
    from services.binding_attention import REASON_SUCCESSOR_WITHOUT_KEY, https_left_behind_for
    refid = https_left_behind_for()
    if not refid:
        return None
    successor = Certificate.query.filter_by(refid=refid).first()
    return {
        'reason': REASON_SUCCESSOR_WITHOUT_KEY,
        'successor_id': successor.id if successor else None,
        'successor_refid': refid,
        'successor_descr': successor.descr if successor else None,
        'successor_has_key': bool(successor and successor.has_private_key),
        'successor_archived': bool(successor and successor.archived),
    }


def _colons(hexdigest):
    return ':'.join(hexdigest[i:i+2].upper() for i in range(0, len(hexdigest), 2))


def _served(recorded):
    """The certificate this worker's listener presents, against *recorded* (the file on disk):
    ``matches`` is False for a certificate written but not served yet, None when unknown here."""
    from utils.listener_tls import served_fingerprint
    served = served_fingerprint()
    if not served:
        return {'fingerprint': None, 'matches': None}
    return {'fingerprint': _colons(served), 'matches': served == recorded}


def _served_answer(done, extra=None):
    """The answer once the HTTPS files changed: whether the listener reload left (#452)."""
    from utils.listener_tls import FAILED, RELOADING
    outcome, msg = restart_to_serve()
    if outcome == FAILED:
        return success_response(message=f"{done}, but the TLS listener was not reloaded: {msg}",
                                data={'listener_reload': outcome, 'error': msg, **(extra or {})})
    if outcome == RELOADING:
        message = f"{done}. The TLS listener reloads and serves it in a few seconds."
    else:
        message = f"{done}. {msg}"
    return success_response(message=message, data={'listener_reload': outcome, **(extra or {})})


# Names an installation carries by default, which say nothing of how it is reached
_DEFAULT_LOCAL_NAMES = ('localhost', 'ucm.local', 'ucm.example.com')


def _chain_gap_of(cert, written=None):
    """``(gap, left out)``: what the chain UCM knows above *cert* lacks (``chain_gap`` of an export, None when
    complete), and the names of its CAs that *written*, the text applied, does not hold."""
    from utils.delivered_chain import chain_gap, not_built
    from services.https_binding import with_ca_chain
    try:
        leaf, *above = x509.load_pem_x509_certificates(
            with_ca_chain(cert, base64.b64decode(cert.crt).decode('utf-8')).encode())
        gap = chain_gap(leaf, above)
        served = x509.load_pem_x509_certificates(written.encode()) if written else above
        left_out = [c.subject.rfc4514_string() for c in above if c not in served]
    except Exception as exc:  # noqa: BLE001  # told only, never a reason to refuse the certificate
        return not_built(cert.issuer, exc, logger).as_data(), []
    return gap.as_data() if gap else None, left_out


def _name_check(cert):
    """Whether *cert* covers the names this interface is reached by: a warning, never a refusal.

    The references are the request host, the host of base_url, UCM_FQDN and FQDN; behind a
    trusted proxy the browser sees the proxy's certificate, so no verdict is given.
    """
    from urllib.parse import urlsplit
    from services.https_binding import _decode
    from utils.hsts import build_hsts_header
    from utils.tls_names import host_matches, presented_names, reference_host

    leaf = x509.load_pem_x509_certificate(_decode(cert.crt).encode('utf-8'))
    dns, ips = presented_names(leaf)
    answer = {'names': list(dns) + [str(ip) for ip in ips], 'references': [], 'covered': None,
              'hsts': build_hsts_header() is not None, 'skipped': None}
    if (current_app.config.get('TRUSTED_PROXY_HOPS') or 0) > 0:
        answer['skipped'] = 'behind_proxy'
        return answer
    row = SystemConfig.query.filter_by(key='base_url').first()
    try:
        base_host = urlsplit(row.value).hostname if row and row.value else None
    except ValueError:
        base_host = None
    # UCM_FQDN (Docker) and FQDN (DEB, RPM), a local default name counted for nothing
    fqdns = [name for name in ((os.environ.get(var) or '').strip() for var in ('UCM_FQDN', 'FQDN'))
             if name.lower().rstrip('.') not in _DEFAULT_LOCAL_NAMES]
    seen = set()
    for host, source in ((reference_host(request.host), 'request'), (base_host, 'base_url'),
                         *((name, 'fqdn') for name in fqdns)):
        if not host or host.lower().rstrip('.') in seen:
            continue
        seen.add(host.lower().rstrip('.'))
        answer['references'].append(
            {'host': host, 'source': source, 'covered': host_matches(host, dns, ips)})
    answer['covered'] = all(ref['covered'] for ref in answer['references'])
    return answer


def _uncovered(check):
    return [ref['host'] for ref in check.get('references', []) if not ref['covered']]


@bp.route('/api/v2/system/https/name-check', methods=['GET'])
@require_auth(['admin:system'])
def https_name_check():
    """Whether a managed certificate covers the names this interface is reached by, and what the chain
    served with it would lack (read only)."""
    cert_id = request.args.get('cert_id', type=int)
    if not cert_id:
        return error_response("Certificate ID required", 400)
    cert = db.session.get(Certificate, cert_id)
    if not cert:
        return error_response("Certificate not found", 404)
    if not cert.crt:
        return error_response("Certificate has not been issued - cannot use for HTTPS", 400)
    try:
        return success_response(data={**_name_check(cert), 'chain_gap': _chain_gap_of(cert)[0]})
    except ValueError as exc:
        logger.warning(f"HTTPS name check: certificate {cert.refid} unreadable: {exc}")
        return error_response("The certificate could not be read", 400)


@bp.route('/api/v2/system/https/cert-info', methods=['GET'])
@require_auth(['read:settings'])
def get_https_cert_info():
    """Get information about the current HTTPS certificate"""
    data_dir = os.environ.get('DATA_DIR', '/opt/ucm/data')
    cert_path = Path(os.environ.get('HTTPS_CERT_PATH', f'{data_dir}/https_cert.pem'))

    if not cert_path.exists():
        return success_response(data={
            'common_name': 'Not configured',
            'issuer': '-',
            'valid_from': None,
            'valid_to': None,
            'fingerprint': '-',
            'type': 'none'
        })

    try:
        cert_pem = cert_path.read_bytes()
        cert = x509.load_pem_x509_certificate(cert_pem)

        # Extract subject CN
        cn = most_specific_common_name(cert.subject)

        # Extract issuer CN
        issuer_cn = most_specific_common_name(cert.issuer)

        # Check if self-signed
        is_self_signed = cert.subject == cert.issuer

        # Calculate fingerprint
        fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        fingerprint_formatted = _colons(fingerprint)

        # Dedicated binding (#303 M1): which managed certificate follows
        # renewals automatically, surfaced so the UI can show it (#303 follow-up)
        bound = None
        try:
            from services.https_binding import get_bound_refid
            bound_refid = get_bound_refid()
            if bound_refid:
                from models import Certificate
                row = Certificate.query.filter_by(refid=bound_refid).first()
                bound = {
                    'refid': bound_refid,
                    'descr': row.descr if row else None,
                    'common_name': row.common_name if row else None,
                    'exists': bool(row and row.crt and row.prv),
                    'needs_attention': _https_attention(),
                }
        except Exception as e:
            logger.warning(f"Could not resolve HTTPS binding: {e}")

        return success_response(data={
            'bound_certificate': bound,
            'served': _served(fingerprint),
            'common_name': cn or 'Unknown',
            'issuer': issuer_cn or 'Unknown',
            'valid_from': utc_isoformat(cert.not_valid_before_utc),
            'valid_to': utc_isoformat(cert.not_valid_after_utc),
            'fingerprint': fingerprint_formatted,
            'type': 'Self-Signed' if is_self_signed else 'CA-Signed',
            'serial': format(cert.serial_number, 'x').upper()
        })
    except Exception as e:
        logger.error(f"Failed to read HTTPS cert: {e}")
        return success_response(data={
            'common_name': 'Error reading certificate',
            'issuer': 'Unknown',
            'valid_from': None,
            'valid_to': None,
            'fingerprint': '-',
            'type': 'error'
        })


@bp.route('/api/v2/system/https/unbind', methods=['POST'])
@require_auth(['admin:system'])
def unbind_https_cert():
    """Stop following renewals of the bound HTTPS certificate (#303 M1).

    The files currently on disk are left untouched; only the automatic
    re-materialization on renewal stops.
    """
    from services.https_binding import get_bound_refid, set_bound_refid

    refid = get_bound_refid()
    if not refid:
        return error_response('No certificate is bound to HTTPS', 400)
    set_bound_refid('')
    AuditService.log_action(
        action='https_apply', resource_type='system', resource_id='ucm',
        resource_name='HTTPS binding',
        details=f'HTTPS certificate binding cleared (was {refid})', success=True,
    )
    return success_response(message='HTTPS certificate binding cleared')


def _ha_unrecorded_message(refid):
    """The 500 of an HA apply whose binding was not stored: the other nodes serve what the
    binding names, which may already be *refid*."""
    try:
        from services.https_binding import get_bound_refid
        db.session.rollback()
        if get_bound_refid() == refid:
            return ("Certificate applied on this node: the binding could not be stored, but it "
                    "already names this certificate, which the other nodes serve")
    except Exception:
        db.session.rollback()
    return "Certificate applied on this node only: the binding could not be stored"


def _unrecorded_message(refid=None):
    """The 500 of a pair written to disk whose binding was not stored (outside HA).

    The next start rewrites the files only when the database names a pair (materialize_https);
    a binding that already names *refid*, the certificate just written, rewrites that one.
    """
    base = "Certificate written but not recorded: the service was not restarted"
    try:
        from services import shared_files
        from services.https_binding import get_bound_refid
        db.session.rollback()
        bound = get_bound_refid()
        if refid and bound == refid:
            return f"{base}, and its next start serves this certificate"
        named = bool(bound) or any(shared_files.read_file(name) is not None for name in (
            shared_files.HTTPS_RESTORED, shared_files.HTTPS_GENERATED))
    except Exception:
        db.session.rollback()
        return base
    return f"{base}, and its next start serves {'the previous' if named else 'this'} certificate"


@bp.route('/api/v2/system/https/regenerate', methods=['POST'])
@require_auth(['admin:system'])
def regenerate_https_cert():
    """Regenerate self-signed HTTPS certificate"""
    data = request.json or {}
    common_name = data.get('common_name', 'localhost')
    from utils.validity import (SECONDS_PER_DAY, ValidityOutOfRange, coerce_validity_days, days_rule, end_after,
                                validity_days_in_range)
    validity_days = coerce_validity_days(data.get('validity_days', 365))
    if validity_days is None or not validity_days_in_range(validity_days):
        return error_response(f'validity_days must be an integer ({days_rule()})', 400)

    try:
        # Generate private key
        private_key = key_algorithms.generate(BASELINE_ISSUE_KEY)
        # A key pair UCM generated (BR 6.1.1.3), committed before any later rollback
        from models.generated_key import remember_generated_key
        remember_generated_key(private_key.public_key())
        db.session.commit()

        # Build certificate
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "NL"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Ultimate Certificate Manager"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64]),
        ])

        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(private_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(end_after(now, validity_days * SECONDS_PER_DAY))
            .add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName(common_name),
                    x509.DNSName("localhost"),
                ]),
                critical=False,
            )
            .sign(private_key, hashes.SHA256())
        )

        cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode('ascii')
        key_pem = private_key_to_pem(private_key).decode('ascii')
        from boot_config import write_https_pair
        from services.https_binding import _paths, set_bound_refid
        from services import shared_files
        cert_path, key_path = _paths()
        write_https_pair(cert_path, key_path, cert_pem, key_pem,
                         backup_suffix=utc_now().strftime('%Y%m%d_%H%M%S'))

        current_app.logger.info(f"Regenerated HTTPS certificate for {common_name}")

        # A regenerated self-signed certificate replaces any bound managed one (#303).
        # HA: the pair is kept for the other nodes, which write it as they restart.
        try:
            if ha_enabled():
                import json
                shared_files.store_file(shared_files.HTTPS_GENERATED,
                                 json.dumps({'crt': cert_pem, 'key': key_pem}).encode('utf-8'),
                                 actor=_actor())
            else:
                shared_files.drop_file(shared_files.HTTPS_GENERATED)
            shared_files.drop_file(shared_files.HTTPS_RESTORED)
            set_bound_refid('')
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Could not store the regenerated HTTPS certificate: {e}")
            # Not restarted: the next start writes the pair the database still names, if any
            message = ("Certificate regenerated on this node only: it could not be stored "
                       "for the other nodes") if ha_enabled() else _unrecorded_message()
            AuditService.log_action(
                action='https_regenerate', resource_type='system',
                resource_name='HTTPS Certificate',
                details=f'Regenerated self-signed HTTPS certificate for {common_name}: {message}',
                success=False)
            return error_response(message, 500)

        AuditService.log_action(
            action='https_regenerate',
            resource_type='system',
            resource_name='HTTPS Certificate',
            details=f'Regenerated self-signed HTTPS certificate for {common_name}',
            success=True
        )

        return _served_answer("Certificate regenerated")

    except ValidityOutOfRange as e:
        # Accepted at the route's clock, the end reaches 9999-12-31T23:59:59Z at the signature's
        return error_response(str(e), 400)
    except Exception as e:
        current_app.logger.error(f"Failed to regenerate HTTPS cert: {e}")
        return error_response("Failed to regenerate certificate", 500)


@bp.route('/api/v2/system/https/apply', methods=['POST'])
@require_auth(['admin:system'])
def apply_https_cert():
    """Apply a managed certificate to HTTPS"""
    data = request.json
    cert_id = data.get('cert_id')

    if not cert_id:
        return error_response("Certificate ID required", 400)

    cert = db.session.get(Certificate, cert_id)
    if not cert:
        return error_response("Certificate not found", 404)

    # Verify cert has private key
    if not cert.prv:
        return error_response("Certificate has no private key - cannot use for HTTPS", 400)
    from utils.kept_keys import refuse_kept_key
    kept = refuse_kept_key(cert)
    if kept:
        return kept
    if not cert.crt:
        return error_response("Certificate has not been issued - cannot use for HTTPS", 400)
    if cert.revoked:
        return error_response("Certificate is revoked - cannot use for HTTPS", 400)
    if cert.valid_to is not None and to_naive_utc(cert.valid_to) <= utc_now():
        return error_response("Certificate has expired - cannot use for HTTPS", 400)

    try:
        from boot_config import HttpsNotLoadable
        from services.https_binding import https_key_pem, materialize_https_cert, set_bound_refid
        try:
            https_key_pem(cert)
        except ValueError as exc:
            logger.error(f"HTTPS apply: private key unreadable: {exc}")
            return error_response(
                "The private key of this certificate could not be read. "
                "The certificate and key in use were not replaced", 400)

        # Told, never refused: UCM cannot know every name it is reached by
        try:
            name_check = _name_check(cert)
        except ValueError:
            name_check = None
        # Leaf, chain and key, written whole or not at all (also how every node writes it at start)
        try:
            full_cert = materialize_https_cert(cert)
        except HttpsNotLoadable as exc:
            logger.error(f"HTTPS apply: certificate {cert.refid} refused: {exc}")
            return error_response(
                f"UCM could not serve HTTPS with this certificate: {exc}. "
                "The certificate and key in use were not replaced", 400)
        chain, left_out = _chain_gap_of(cert, full_cert)
        current_app.logger.info(f"Applied certificate {cert.refid} as HTTPS cert")

        # Remember the binding so a renewal re-materializes the files (#303), and so the
        # other nodes (HA) write the same files when they restart
        # Read before binding: a failed binding rolls back and expires the instance
        refid, label = cert.refid, cert.descr or cert.refid
        try:
            set_bound_refid(refid, chain=full_cert)
        except Exception as e:
            current_app.logger.warning(f"Could not persist HTTPS binding: {e}")
            # Not restarted: the next start writes the certificate the database still names, if any
            message = _ha_unrecorded_message(refid) if ha_enabled() else _unrecorded_message(refid)
            AuditService.log_action(
                action='https_apply', resource_type='system', resource_id=str(cert_id),
                resource_name=label,
                details=f'Applied certificate {refid} as HTTPS certificate: {message}',
                success=False)
            return error_response(message, 500)

        AuditService.log_action(
            action='https_apply',
            resource_type='system',
            resource_id=str(cert_id),
            resource_name=cert.descr or cert.refid,
            details=f'Applied certificate {cert.refid} as HTTPS certificate'
            + (f"; names not covered: {', '.join(_uncovered(name_check))}"
               if name_check and _uncovered(name_check) else '')
            + ('' if not chain else '; its chain could not be checked' if chain['position'] == 'not-built'
               else f"; served without the CA {chain['missing_issuer']} above it")
            + (f"; the TLS listener refuses {'; '.join(left_out)}, not served" if left_out else ''),
            success=True
        )

        return _served_answer(
            'Certificate applied' + (', its chain is incomplete' if chain and chain['position'] == 'direct' else ''),
            {'name_check': name_check, 'chain_gap': chain, 'chain_left_out': left_out})

    except Exception as e:
        current_app.logger.error(f"Failed to apply HTTPS cert: {e}")
        return error_response("Failed to apply certificate", 500)
