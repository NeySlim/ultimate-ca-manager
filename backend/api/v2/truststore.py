"""
TrustStore Management Routes v2.0
/api/v2/truststore/* - Manage trusted certificates
"""

from flask import Blueprint, request, g
from auth.unified import require_auth
from utils.json_body import optional_json_object
from utils.response import success_response, error_response, created_response, no_content_response, ALREADY_STORED
from utils.db_transaction import safe_commit
from utils.sanitize import content_disposition
from utils.export_pems import readable_pems, skipped_headers, nothing_readable
from utils.export_slices import RestoredWhileRead, in_slices, one_database
from utils.cooperative import give_turn
from sqlalchemy import select
from models import db
from models.truststore import TrustedCertificate
from services.audit_service import AuditService
from services.deletion_blockers import parse_bulk_ids
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.hazmat.backends import default_backend
import hashlib
from datetime import datetime, timedelta
import base64
import os

bp = Blueprint('truststore_v2', __name__)
import logging
from utils.datetime_utils import utc_now, utc_isoformat
from utils.days_remaining import days_remaining as compute_days_remaining
from utils.certificate_readability import UnreadableCertificate, raise_if_not_der, require_readable_extensions
from utils.trust_pem import (PrivateKeyInEntry, canonical_certificates, certificate_blocks, holds_private_key,
                             is_der_certificate, opens_a_pem_certificate)

logger = logging.getLogger(__name__)


# Hardening — whitelist purposes and cap sizes
_VALID_PURPOSES = {'root_ca', 'intermediate_ca', 'system', 'custom', 'code_signing', 'email'}
_MAX_PEM_BYTES = 256 * 1024   # 256 KB — well above any X.509 cert
_MAX_SYNC_LIMIT = 1000
SYSTEM_CA_BUNDLE = '/etc/ssl/certs/ca-certificates.crt'


def _validate_purpose(purpose):
    if purpose not in _VALID_PURPOSES:
        return False, f'Invalid purpose. Allowed: {", ".join(sorted(_VALID_PURPOSES))}'
    return True, None


def parse_certificate(pem_data):
    """Details of the entry's first certificate; the entry is judged and fingerprinted by it."""
    try:
        cert = x509.load_pem_x509_certificate(pem_data.encode(), default_backend())
        require_readable_extensions(cert)

        # Extract subject and issuer
        subject = cert.subject.rfc4514_string()
        issuer = cert.issuer.rfc4514_string()
        
        # Calculate fingerprints
        cert_der = cert.public_bytes(serialization.Encoding.DER)
        fp_sha256 = hashlib.sha256(cert_der).hexdigest()
        fp_sha1 = hashlib.sha1(cert_der, usedforsecurity=False).hexdigest()
        
        return {
            'subject': subject,
            'issuer': issuer,
            'serial_number': format(cert.serial_number, 'X'),
            'not_before': cert.not_valid_before_utc,
            'not_after': cert.not_valid_after_utc,
            'fingerprint_sha256': fp_sha256,
            'fingerprint_sha1': fp_sha1,
        }
    except UnreadableCertificate:
        raise
    except Exception as e:
        raise ValueError(f'Invalid certificate: {str(e)}')


def parse_entry(pem_data):
    """``(PEM to store, details)``: the entry's certificates re-serialized, never the text received.

    Raises PrivateKeyInEntry for an entry carrying a private key, ValueError for a certificate block
    that cannot be read or is left open."""
    try:
        pem, _ = canonical_certificates(pem_data)
    except PrivateKeyInEntry:
        raise
    except Exception as e:
        raise_if_not_der(e)
        raise ValueError(f'Invalid certificate: {type(e).__name__}')
    return pem, parse_certificate(pem)


def parse_der_certificate(der_data):
    """Parse DER-encoded certificate"""
    try:
        cert = x509.load_der_x509_certificate(der_data, default_backend())
        pem_data = cert.public_bytes(serialization.Encoding.PEM).decode('utf-8')
        return pem_data, parse_certificate(pem_data)
    except UnreadableCertificate:
        raise
    except Exception as e:
        raise_if_not_der(e, labelled=False)
        raise ValueError(f'Invalid DER certificate: {str(e)}')


@bp.route('/api/v2/truststore/stats', methods=['GET'])
@require_auth(['read:truststore'])
def get_truststore_stats():
    """Get trust store statistics"""
    now = utc_now()
    
    total = TrustedCertificate.query.count()
    root_cas = TrustedCertificate.query.filter_by(purpose='root_ca').count()
    intermediate_cas = TrustedCertificate.query.filter_by(purpose='intermediate_ca').count()
    expired = TrustedCertificate.query.filter(TrustedCertificate.not_after <= now).count()
    
    return success_response(data={
        'total': total,
        'root_ca': root_cas,
        'intermediate_ca': intermediate_cas,
        'expired': expired,
        'valid': total - expired
    })


@bp.route('/api/v2/truststore/import', methods=['POST'])
@require_auth(['write:truststore'])
def import_trusted_certificate():
    """
    Import certificate via file upload
    
    Supports PEM and DER formats
    """
    if 'file' not in request.files:
        return error_response('No file provided', 400)
    
    file = request.files['file']
    if not file.filename:
        return error_response('No file selected', 400)
    
    from utils.file_validation import validate_upload, CERT_EXTENSIONS
    try:
        file_content, safe_filename = validate_upload(file, CERT_EXTENSIONS)
    except ValueError as e:
        logger.error(f'Trust store file validation failed: {e}')
        return error_response('Invalid file upload', 400)
    
    name = request.form.get('name', safe_filename.rsplit('.', 1)[0])
    purpose = request.form.get('purpose', 'custom')
    description = request.form.get('description', '')
    notes = request.form.get('notes', '')

    ok, err = _validate_purpose(purpose)
    if not ok:
        return error_response(err, 400)
    
    try:
        # A DER certificate first: a field of it may name any armour line. Then PEM when a
        # certificate block opens in the file (the legacy label included), else the DER refusal.
        if is_der_certificate(file_content):
            pem_data, cert_details = parse_der_certificate(file_content)
        elif holds_private_key(file_content):
            raise PrivateKeyInEntry()
        elif opens_a_pem_certificate(file_content):
            pem_data, cert_details = parse_entry(file_content.decode('utf-8'))
        else:
            pem_data, cert_details = parse_der_certificate(file_content)
        
        # Check if already exists
        existing = TrustedCertificate.query.filter_by(
            fingerprint_sha256=cert_details['fingerprint_sha256']
        ).first()
        
        if existing:
            return error_response(f'Certificate already in trust store as "{existing.name}"', 409, ALREADY_STORED)
        
        # Create trusted certificate
        trusted_cert = TrustedCertificate(
            name=name,
            description=description,
            certificate_pem=pem_data,
            fingerprint_sha256=cert_details['fingerprint_sha256'],
            fingerprint_sha1=cert_details['fingerprint_sha1'],
            subject=cert_details['subject'],
            issuer=cert_details['issuer'],
            serial_number=cert_details['serial_number'],
            not_before=cert_details['not_before'],
            not_after=cert_details['not_after'],
            purpose=purpose,
            added_by=g.current_user.username,
            notes=notes
        )
        
        db.session.add(trusted_cert)
        ok, err = safe_commit(logger, "Failed to add certificate to trust store")
        if not ok:
            return err

        AuditService.log_action(
            action='truststore_import',
            resource_type='truststore',
            resource_id=trusted_cert.id,
            resource_name=trusted_cert.name,
            details=f'Imported certificate: {trusted_cert.name}',
            success=True
        )
        
        return created_response(
            data=trusted_cert.to_dict(),
            message=f'Certificate "{name}" imported to trust store'
        )
        
    except (UnreadableCertificate, PrivateKeyInEntry) as e:
        db.session.rollback()
        return error_response(str(e), 400)
    except ValueError as e:
        db.session.rollback()
        logger.error(f'Trust store import validation error: {e}')
        return error_response('Invalid certificate data', 400)
    except Exception as e:
        db.session.rollback()
        logger.error(f'Trust store import failed: {e}')
        return error_response('Import failed', 500)


@bp.route('/api/v2/truststore', methods=['GET'])
@require_auth(['read:truststore'])
def list_trusted_certificates():
    """
    List all trusted certificates
    
    Query params:
    - purpose: Filter by purpose
    - search: Search name, subject, fingerprint
    """
    purpose = request.args.get('purpose')
    search = request.args.get('search', '').strip()
    
    query = TrustedCertificate.query
    
    if purpose:
        query = query.filter_by(purpose=purpose)
    
    if search:
        safe_search = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        search_pattern = f'%{safe_search}%'
        query = query.filter(
            db.or_(
                TrustedCertificate.name.ilike(search_pattern, escape='\\'),
                TrustedCertificate.subject.ilike(search_pattern, escape='\\'),
                TrustedCertificate.fingerprint_sha256.ilike(search_pattern, escape='\\')
            )
        )
    
    certs = query.order_by(TrustedCertificate.added_at.desc()).all()
    
    return success_response(
        data=[cert.to_dict() for cert in certs]
    )


@bp.route('/api/v2/truststore', methods=['POST'])
@require_auth(['write:truststore'])
def add_trusted_certificate():
    """
    Add certificate to trust store

    POST /api/v2/truststore with a JSON body carrying `name` (required),
    `description`, `certificate_pem` (required), `purpose` (e.g. `root_ca`)
    and `notes`.
    """
    data = request.get_json()
    
    # Required fields
    if not data.get('name'):
        return error_response('Name is required', 400)
    if not data.get('certificate_pem'):
        return error_response('Certificate PEM is required', 400)

    # Cap PEM size to prevent DoS via large payloads
    pem = data['certificate_pem']
    if isinstance(pem, str) and len(pem.encode('utf-8', errors='ignore')) > _MAX_PEM_BYTES:
        return error_response(f'Certificate PEM too large (max {_MAX_PEM_BYTES // 1024} KB)', 413)

    # Whitelist purpose
    ok, err = _validate_purpose(data.get('purpose', 'custom'))
    if not ok:
        return error_response(err, 400)
    
    # Parse certificate
    if not isinstance(pem, str):
        return error_response('Invalid certificate data', 400)
    try:
        pem, cert_details = parse_entry(pem)
    except (UnreadableCertificate, PrivateKeyInEntry) as e:
        return error_response(str(e), 400)
    except ValueError as e:
        logger.error(f'Trust store certificate parse failed: {e}')
        return error_response('Invalid certificate data', 400)
    
    # Check if already exists (by fingerprint)
    existing = TrustedCertificate.query.filter_by(
        fingerprint_sha256=cert_details['fingerprint_sha256']
    ).first()
    
    if existing:
        return error_response('Certificate already in trust store', 409, ALREADY_STORED)
    
    # Create trusted certificate
    trusted_cert = TrustedCertificate(
        name=data['name'],
        description=data.get('description', ''),
        certificate_pem=pem,
        fingerprint_sha256=cert_details['fingerprint_sha256'],
        fingerprint_sha1=cert_details['fingerprint_sha1'],
        subject=cert_details['subject'],
        issuer=cert_details['issuer'],
        serial_number=cert_details['serial_number'],
        not_before=cert_details['not_before'],
        not_after=cert_details['not_after'],
        purpose=data.get('purpose', 'custom'),
        added_by=g.current_user.username,
        notes=data.get('notes', '')
    )
    
    try:
        db.session.add(trusted_cert)
        db.session.commit()
        
        AuditService.log_action(
            action='truststore_add',
            resource_type='truststore',
            resource_id=str(trusted_cert.id),
            resource_name=trusted_cert.name,
            details=f'Added certificate to trust store: {trusted_cert.name}',
            success=True
        )
        
        return created_response(
            data=trusted_cert.to_dict(),
            message=f'Certificate {trusted_cert.name} added to trust store'
        )
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to add certificate to trust store: {e}')
        return error_response('Failed to add certificate', 500)


@bp.route('/api/v2/truststore/<int:cert_id>', methods=['GET'])
@require_auth(['read:truststore'])
def get_trusted_certificate(cert_id):
    """Get single trusted certificate details"""
    cert = db.session.get(TrustedCertificate, cert_id)
    if not cert:
        return error_response('Certificate not found', 404)
    
    return success_response(data=cert.to_dict())


@bp.route('/api/v2/truststore/<int:cert_id>', methods=['DELETE'])
@require_auth(['delete:truststore'])
def remove_trusted_certificate(cert_id):
    """
    Remove certificate from trust store
    
    DELETE /api/v2/truststore/{cert_id}
    """
    cert = db.session.get(TrustedCertificate, cert_id)
    if not cert:
        return error_response('Certificate not found', 404)
    
    cert_name = cert.name
    
    try:
        db.session.delete(cert)
        db.session.commit()
        
        AuditService.log_action(
            action='truststore_remove',
            resource_type='truststore',
            resource_id=str(cert_id),
            resource_name=cert_name,
            details=f'Removed certificate from trust store: {cert_name}',
            success=True
        )
        
        return success_response(message=f'Certificate {cert_name} removed from trust store')
    except Exception as e:
        db.session.rollback()
        logger.error(f'Failed to remove certificate from trust store: {e}')
        return error_response('Failed to remove certificate', 500)


@bp.route('/api/v2/truststore/bulk/delete', methods=['POST'])
@require_auth(['delete:truststore'])
def bulk_remove_trusted_certificates():
    """Remove several certificates from the trust store in one transaction."""
    ids, ids_error = parse_bulk_ids(request.get_json(silent=True))
    if ids_error:
        return ids_error

    results = {'success': [], 'failed': []}
    names = []
    for cert_id in ids:
        cert = None
        if isinstance(cert_id, int) and not isinstance(cert_id, bool):
            cert = db.session.get(TrustedCertificate, cert_id)
        if cert is None:
            results['failed'].append({'id': cert_id, 'error': 'Not found'})
            continue
        names.append(cert.name)
        db.session.delete(cert)
        results['success'].append(cert_id)

    if results['success']:
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f'Failed to bulk remove certificates from trust store: {e}')
            return error_response('Failed to remove certificates', 500)

        AuditService.log_action(
            action='truststore_bulk_remove',
            resource_type='truststore',
            resource_id=','.join(str(i) for i in results['success']),
            resource_name=f'{len(results["success"])} certificates',
            details=f'Removed {len(results["success"])} certificates from trust store: {", ".join(names)}',
            success=True
        )

    return success_response(data=results, message=f'{len(results["success"])} certificates removed')


@bp.route('/api/v2/truststore/sync', methods=['POST'])
@require_auth(['write:truststore'])
def sync_trust_store():
    """
    Synchronize trust store with system CA bundle
    
    POST /api/v2/truststore/sync
    {
        "source": "system",  # "system" reads from /etc/ssl/certs
        "limit": 50          # Optional: limit number of certs to import
    }
    """
    data = request.get_json() or {}
    source = data.get('source', 'system')
    try:
        limit = int(data.get('limit', 50))
    except (TypeError, ValueError):
        return error_response('limit must be an integer', 400)
    if limit < 1 or limit > _MAX_SYNC_LIMIT:
        return error_response(f'limit must be between 1 and {_MAX_SYNC_LIMIT}', 400)
    
    CA_BUNDLE_PATH = SYSTEM_CA_BUNDLE

    if source != 'system':
        return error_response('Only "system" source is currently supported', 400)
    
    if not os.path.exists(CA_BUNDLE_PATH):
        return error_response(f'System CA bundle not found at {CA_BUNDLE_PATH}', 404)
    
    # Read and parse CA bundle
    with open(CA_BUNDLE_PATH, 'r') as f:
        bundle_content = f.read()

    # Split into individual certificates
    certs_pem = []
    current_cert = []
    in_cert = False

    for line in bundle_content.split('\n'):
        if '-----BEGIN CERTIFICATE-----' in line:
            in_cert = True
            current_cert = [line]
        elif '-----END CERTIFICATE-----' in line:
            current_cert.append(line)
            certs_pem.append('\n'.join(current_cert))
            in_cert = False
            current_cert = []
        elif in_cert:
            current_cert.append(line)

    new_count = 0
    skipped_count = 0
    error_count = 0

    for pem in certs_pem[:limit]:
        try:
            pem, cert_details = parse_entry(pem)

            # Check if already exists
            existing = TrustedCertificate.query.filter_by(
                fingerprint_sha256=cert_details['fingerprint_sha256']
            ).first()

            if existing:
                skipped_count += 1
                continue

            # Extract CN for name
            from utils.dn_parse import stored_dn_common_name
            cn = stored_dn_common_name(cert_details['subject'])

            name = cn or f"System CA {cert_details['fingerprint_sha256'][:8]}"

            trusted_cert = TrustedCertificate(
                name=name,
                description='Imported from system CA bundle',
                certificate_pem=pem,
                fingerprint_sha256=cert_details['fingerprint_sha256'],
                fingerprint_sha1=cert_details['fingerprint_sha1'],
                subject=cert_details['subject'],
                issuer=cert_details['issuer'],
                serial_number=cert_details['serial_number'],
                not_before=cert_details['not_before'],
                not_after=cert_details['not_after'],
                purpose='system',
                added_by='system_sync',
                notes='Auto-imported from /etc/ssl/certs/ca-certificates.crt'
            )

            db.session.add(trusted_cert)
            new_count += 1

        except Exception as e:
            error_count += 1
            continue

    ok, err = safe_commit(logger, "Failed to sync trust store")
    if not ok:
        return err

    AuditService.log_action(
        action='truststore_sync',
        resource_type='truststore',
        resource_name='System CA Bundle',
        details=f'Synced {new_count} new certificates from system',
        success=True
    )

    return success_response(
        message=f'Trust store synchronized: {new_count} new, {skipped_count} already exist',
        data={
            'source': source,
            'total_found': len(certs_pem),
            'new_count': new_count,
            'skipped_count': skipped_count,
            'error_count': error_count
        }
    )


_EXPIRY_STATES = ('expired', 'expiring', 'valid')
# The trust store page warns this many days ahead (frontend TrustStorePage).
TRUST_EXPIRY_WINDOW_DAYS = 90


def _expiry_condition(states):
    """The page's buckets on utils/days_remaining: expired at 0 days left or
    less (the instant of expiry), expiring up to the window, else valid."""
    now = utc_now()
    later = now + timedelta(days=TRUST_EXPIRY_WINDOW_DAYS)
    col = TrustedCertificate.not_after
    parts = {
        'expired': col <= now,
        'expiring': db.and_(col > now, col <= later),
        'valid': db.or_(col.is_(None), col > later),
    }
    return db.or_(*[parts[v] for v in states])


@bp.route('/api/v2/truststore/export', methods=['GET'])
@require_auth(['read:truststore'])
def export_trust_bundle():
    """
    Export trust store as a certificate bundle.
    
    GET /api/v2/truststore/export?format=pem&purpose=root_ca
    
    Query params:
      - format: pem (default), p7b
      - purpose: root_ca, intermediate_ca, system, all (default); may be repeated
      - expiry: expired, expiring, valid; may be repeated (as the page lists them)
    """
    from flask import Response
    
    fmt = request.args.get('format', 'pem')
    purposes = [p for p in request.args.getlist('purpose') if p]
    if not purposes or 'all' in purposes:
        purposes = ['all']
    purpose = '-'.join(purposes)
    
    if fmt not in ('pem', 'p7b'):
        return error_response('Unsupported format. Use: pem, p7b', 400)
    expiries = [v for v in request.args.getlist('expiry') if v]
    if any(v not in _EXPIRY_STATES for v in expiries):
        return error_response('Unsupported expiry. Use: ' + ', '.join(_EXPIRY_STATES), 400)

    try:
        conditions = []
        if purposes != ['all']:
            conditions.append(TrustedCertificate.purpose.in_(purposes))
        if expiries:
            conditions.append(_expiry_condition(expiries))

        with one_database():
            # The ids first, by the access path of the whole rows (a column no index covers)
            ids = [row.id for row in db.session.execute(
                select(TrustedCertificate.id, TrustedCertificate.certificate_pem.is_(None))
                .where(*conditions).order_by(TrustedCertificate.name)).all()]
            names = {}  # by the blocks of each entry: of two alike, the later name

            def entries():
                for chunk in in_slices(ids, lambda part: db.session.execute(
                        select(TrustedCertificate.id, TrustedCertificate.name, TrustedCertificate.certificate_pem)
                        .where(*conditions, TrustedCertificate.id.in_(part))).all()):
                    for entry in chunk:
                        if entry.certificate_pem:
                            names[certificate_blocks(entry.certificate_pem)] = entry.name
                        yield entry.id, entry.certificate_pem

            # an entry is readable when its first certificate is, as when it was added
            pems, skipped = readable_pems(entries(), load=x509.load_pem_x509_certificate)

        if not pems:  # every entry read is in one of the two: neither, none was left to read
            if skipped:
                return nothing_readable(skipped)
            return error_response('No certificates found matching criteria', 404)
        headers = skipped_headers(skipped)
        if fmt == 'pem':
            bundle_lines = []
            for pem in pems:
                bundle_lines.append(f'# {names[pem]}')
                bundle_lines.append(pem.decode().strip())
                bundle_lines.append('')

            headers['Content-Disposition'] = content_disposition(purpose, '-bundle.pem', fallback='all', prefix='truststore-')
            return Response('\n'.join(bundle_lines), mimetype='application/x-pem-file', headers=headers)

        headers['Content-Disposition'] = content_disposition(purpose, '-bundle.p7b', fallback='all', prefix='truststore-')
        certs = []
        for pem in pems:
            certs.append(x509.load_pem_x509_certificate(pem))
            give_turn()
        p7b = pkcs7.serialize_certificates(certs, serialization.Encoding.DER)
        return Response(p7b, mimetype='application/x-pkcs7-certificates', headers=headers)

    except RestoredWhileRead:
        raise
    except Exception as e:
        logger.error(f'Failed to export trust store bundle: {e}')
        return error_response('Failed to export bundle', 500)


@bp.route('/api/v2/truststore/expiring', methods=['GET'])
@require_auth(['read:truststore'])
def get_expiring_trusted_certs():
    """
    Get trusted certificates expiring within N days.
    
    GET /api/v2/truststore/expiring?days=90
    """
    from sqlalchemy import and_
    
    days = request.args.get('days', 90, type=int)
    
    try:
        now = utc_now()
        from datetime import timedelta
        threshold = now + timedelta(days=days)
        
        # Expiring soon (valid but within threshold)
        expiring = TrustedCertificate.query.filter(
            and_(
                TrustedCertificate.not_after != None,
                TrustedCertificate.not_after > now,
                TrustedCertificate.not_after <= threshold
            )
        ).order_by(TrustedCertificate.not_after.asc()).all()
        
        # Already expired
        expired = TrustedCertificate.query.filter(
            and_(
                TrustedCertificate.not_after != None,
                TrustedCertificate.not_after <= now
            )
        ).order_by(TrustedCertificate.not_after.desc()).all()
        
        def cert_to_dict(c):
            days_left = compute_days_remaining(c.not_after, now)
            return {
                'id': c.id,
                'name': c.name,
                'subject': c.subject,
                'purpose': c.purpose,
                'not_after': utc_isoformat(c.not_after),
                'days_remaining': days_left,
                'fingerprint_sha256': c.fingerprint_sha256,
            }
        
        return success_response(data={
            'expiring': [cert_to_dict(c) for c in expiring],
            'expired': [cert_to_dict(c) for c in expired],
            'expiring_count': len(expiring),
            'expired_count': len(expired),
            'threshold_days': days,
        })
    
    except Exception as e:
        logger.error(f'Failed to get expiring certificates: {e}')
        return error_response('Failed to get expiring certificates', 500)


@bp.route('/api/v2/truststore/add-from-ca/<string:ca_refid>', methods=['POST'])
@require_auth(['write:truststore'])
def add_ca_to_truststore(ca_refid):
    """
    Add a managed CA's certificate to the Trust Store.
    
    POST /api/v2/truststore/add-from-ca/<ca_refid>
    Body (optional): { "purpose": "root_ca", "notes": "..." }
    """
    from models import CA
    
    ca = CA.query.filter_by(refid=ca_refid).first()
    if not ca:
        return error_response('CA not found', 404)

    if not ca.crt:
        return error_response('CA is awaiting its certificate', 400)
    
    try:
        pem_data = base64.b64decode(ca.crt).decode('utf-8')
    except Exception:
        return error_response('Failed to decode CA certificate', 500)
    
    # Check if already in Trust Store
    try:
        pem_data, cert_info = parse_entry(pem_data)
    except (UnreadableCertificate, PrivateKeyInEntry) as e:
        return error_response(str(e), 400)
    except ValueError:
        return error_response('Failed to parse CA certificate', 500)
    if not cert_info:
        return error_response('Failed to parse CA certificate', 500)
    
    existing = TrustedCertificate.query.filter_by(
        fingerprint_sha256=cert_info['fingerprint_sha256']
    ).first()
    if existing:
        return error_response('This CA is already in the Trust Store', 409, ALREADY_STORED)
    
    body, refused = optional_json_object()
    if refused:
        return refused
    purpose = body.get('purpose', 'root_ca' if ca.is_root else 'intermediate_ca')

    ok, err = _validate_purpose(purpose)
    if not ok:
        return error_response(err, 400)
    
    trusted = TrustedCertificate(
        name=ca.common_name or ca.descr or cert_info['subject'],
        certificate_pem=pem_data,
        subject=cert_info['subject'],
        issuer=cert_info['issuer'],
        serial_number=cert_info['serial_number'],
        not_before=cert_info['not_before'],
        not_after=cert_info['not_after'],
        fingerprint_sha256=cert_info['fingerprint_sha256'],
        fingerprint_sha1=cert_info['fingerprint_sha1'],
        purpose=purpose,
        added_by=g.current_user.username,
        notes=body.get('notes', f'Added from managed CA: {ca.descr or ca.common_name}'),
    )
    
    db.session.add(trusted)
    ok, _err = safe_commit(logger, "Failed to add trusted certificate from CA")
    if not ok:
        return _err
    
    AuditService.log_action(
        action='truststore.add_from_ca',
        resource_type='truststore',
        resource_id=str(trusted.id),
        resource_name=trusted.name,
        details=f'Added managed CA "{ca.common_name or ca.descr}" to Trust Store'
    )
    
    return created_response(data={
        'id': trusted.id,
        'name': trusted.name,
        'fingerprint_sha256': trusted.fingerprint_sha256,
        'purpose': trusted.purpose,
    }, message=f'CA "{trusted.name}" added to Trust Store')
