"""
External-CSR CA lifecycle routes (#298)

A CA created with type='external' holds its key pair (local or HSM) and a
CA-flavored CSR; the certificate is signed by an external CA (typically an
offline root) and installed here. The private key never leaves UCM.
"""

from . import bp
from fips_mode import FipsRestricted
from flask import request, g, Response
import base64
import logging

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from auth import ca_scope
from auth.unified import require_auth
from utils.json_body import optional_json_object
from utils.response import success_response, error_response, LATER_CERTIFICATE_HELD
from utils.file_validation import validate_upload, CERT_EXTENSIONS
from utils.sanitize import content_disposition
from services.ca_service import CAService
from services.ca.signature_scheme import ca_public_key
from services import compromised_keys
from services.import_service import (
    CertificateAlreadyHeld, CrossCertificateImport, ImportConflict, LaterCertificateHeld, cross_mode_from,
    holds_certificate, keyless_duplicate_warnings)
from utils.certificate_readability import UnreadableCertificate, load_certificate, require_readable_extensions
from services.crl import CRLService, ExternalCRLConflict, ExternalCRLIncomplete
from models import CA, db
from models.ca_parent_lock import PARENT_GONE, ParentGone
from utils import key_algorithms, notices as notices_mod
from utils.db_transaction import DEADLOCK_RETRY, is_deadlock

logger = logging.getLogger(__name__)

CRL_EXTENSIONS = {'.crl', '.pem', '.der'}


def _actor_username():
    if hasattr(g, 'user'):
        return g.user.username
    if hasattr(g, 'current_user'):
        return g.current_user.username
    return 'system'


def _load_certificate_pem(data: bytes):
    """Parse an uploaded certificate (PEM or DER) and return PEM bytes."""
    try:
        cert = load_certificate(data)
    except UnreadableCertificate:
        raise
    except Exception:
        cert = load_certificate(data, der=True)
    return require_readable_extensions(cert).public_bytes(serialization.Encoding.PEM)


@bp.route('/api/v2/cas/<int:ca_id>/csr', methods=['GET'])
@require_auth(['read:cas'], ca_scoped=True)
def download_ca_csr(ca_id):
    """Download the CA's outstanding CSR (PEM)."""
    ca = ca_scope.usable_ca(ca_id, 'read:cas')
    if not ca.csr:
        return error_response('No CSR available for this CA', 404)

    csr_pem = base64.b64decode(ca.csr)
    return Response(
        csr_pem,
        mimetype='application/x-pem-file',
        headers={
            'Content-Disposition':
                content_disposition(ca.descr or ca.refid, '.csr', fallback=ca.refid)
        },
    )


def _already_installed(ca):
    duplicates, duplicate_details = keyless_duplicate_warnings(ca, ca_scope.read_scope_of('read:cas'))
    return success_response(data={**ca.to_dict(), 'warnings': duplicates, 'warning_details': duplicate_details},
                            message='CA certificate already installed')


@bp.route('/api/v2/cas/<int:ca_id>/certificate', methods=['POST'])
@require_auth(['write:cas'])
def install_ca_certificate(ca_id):
    """
    Install the externally signed certificate on an external-CSR CA.

    Accepts multipart 'file' (PEM or DER) or 'pem_content' (form or JSON).
    Serves the first activation of a pending CA and same-key renewals — the
    certificate's public key must match the CA's stored private key.
    `cross_mode` is `auto` (default) or `replace`: a cross-certificate (another issuer
    name, or a homonymous root UCM does not hold) is refused with 409 unless `replace`
    is given; over a self-signed root it is always refused, under a revoked chain accepted.
    409 `later_certificate_held` when the CA holds another certificate of this key issued no
    earlier (a certificate of another issuer passes with `replace`); the very certificate it holds
    answers 200 "CA certificate already installed" and changes nothing.
    """
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    cert_data = None
    if 'file' in request.files and request.files['file'].filename:
        try:
            cert_data, _ = validate_upload(request.files['file'], CERT_EXTENSIONS)
        except ValueError as e:
            logger.warning(f"CA certificate upload validation error: {e}")
            return error_response('Invalid file upload', 400)
    elif request.form.get('pem_content'):
        cert_data = request.form.get('pem_content').encode('utf-8')
    elif request.is_json and (request.json or {}).get('pem_content'):
        cert_data = request.json['pem_content'].encode('utf-8')
    if not cert_data:
        return error_response('No certificate file or PEM content provided', 400)

    try:
        cert_pem = _load_certificate_pem(cert_data)
    except UnreadableCertificate as e:
        return error_response(str(e), 400)
    except Exception:
        return error_response('Invalid certificate file', 400)

    raw_mode = request.form.get('cross_mode') or (request.get_json(silent=True) or {}).get('cross_mode')
    cross_mode = cross_mode_from(raw_mode)
    if cross_mode not in ('auto', 'replace'):
        return error_response('cross_mode must be auto or replace on this route', 400)

    # The certificate held again is a no-op: the outstanding request is kept
    try:
        same = holds_certificate(ca, x509.load_pem_x509_certificate(cert_pem))
    except Exception:
        same = False  # unreadable here: complete_external_ca gives the refusal
    if same:
        return _already_installed(ca)
    # After the held certificate, as under the lock in complete_external_ca
    if ca.offline:
        return error_response('CA is offline; restore it before installing a certificate', 409)

    username = _actor_username()
    try:
        ca, warnings, superseded = CAService.complete_external_ca(
            ca, cert_pem, username=username, replace_cross=cross_mode == 'replace', refuse_earlier=True)
    except CertificateAlreadyHeld:
        # Installed meanwhile by another request: the same answer, nothing written or announced
        db.session.rollback()
        ca = db.session.get(CA, ca_id)
        return _already_installed(ca) if ca is not None else error_response('CA not found', 404)
    except LaterCertificateHeld as e:
        db.session.rollback()
        return error_response(str(e), 409, LATER_CERTIFICATE_HELD)
    except ImportConflict as e:
        db.session.rollback()
        return error_response(str(e), 409, e.details, problem_type=e.problem_type)
    except CrossCertificateImport as e:
        db.session.rollback()
        return error_response(str(e), 409, e.details)
    except ParentGone:
        db.session.rollback()
        return error_response(PARENT_GONE, 409)
    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with the FIPS or CA/Browser Forum problem type
    except ValueError as e:
        db.session.rollback()
        logger.info(f"Certificate install refused for CA {ca_id}: {e}")
        return error_response(str(e), 400)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"Failed to install certificate on CA {ca_id}: {e}", exc_info=True)
        return error_response('Failed to install CA certificate', 500)

    # Snapshot before emit — subscribers may commit and expire the instance.
    ca_dict = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca_dict, actor=username, changes={'certificate': 'installed'})

    duplicates, duplicate_details = keyless_duplicate_warnings(ca, ca_scope.read_scope_of('read:cas'))
    data = {**ca_dict, 'warnings': warnings + duplicates, 'warning_details': duplicate_details}
    if superseded:
        # Renewal: the replaced certificate stays valid until its notAfter —
        # only the external root can revoke it, so surface what to revoke.
        data['superseded_serial'] = superseded['serial']
        data['superseded_valid_to'] = superseded['valid_to']

    return success_response(
        data=data,
        message='CA certificate installed'
    )


@bp.route('/api/v2/cas/<int:ca_id>/crl', methods=['POST'])
@require_auth(['write:crl'])
def upload_external_crl(ca_id):
    """
    Install an externally-generated CRL on a key-less/offline CA (#302).

    Accepts multipart 'file' (PEM or DER) or 'pem_content' (form or JSON).
    The CRL must verify against the CA certificate, match its subject, and
    be newer than the currently served one; it is then served at the CA's
    CDP path and consulted by OCSP for this issuer. Its entries enter the CA's register.
    A CRL without a revocation UCM knows as final answers 409 with the list; the same request
    with ``confirm_missing`` set to the list's fingerprint installs it.
    """
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)

    crl_data = None
    if 'file' in request.files and request.files['file'].filename:
        try:
            crl_data, _ = validate_upload(request.files['file'], CRL_EXTENSIONS)
        except ValueError as e:
            logger.warning(f"CRL upload validation error: {e}")
            return error_response('Invalid file upload', 400)
    elif request.form.get('pem_content'):
        crl_data = request.form.get('pem_content').encode('utf-8')
    elif request.is_json and (request.json or {}).get('pem_content'):
        crl_data = request.json['pem_content'].encode('utf-8')
    if not crl_data:
        return error_response('No CRL file or PEM content provided', 400)

    confirmed = request.form.get('confirm_missing')
    if confirmed is None and request.is_json:
        confirmed = request.json.get('confirm_missing')
    if confirmed is not None and not isinstance(confirmed, str):
        return error_response('confirm_missing must be the fingerprint of the missing revocations', 400)

    username = _actor_username()
    try:
        crl_metadata = CRLService.install_external_crl(
            ca.id, crl_data, username=username, confirm_missing=confirmed)
    except ExternalCRLIncomplete as e:
        db.session.rollback()
        logger.info(f"External CRL of CA {ca_id} lacks {e.report['count']} known revocation(s): not installed")
        report = {key: e.report[key] for key in ('count', 'items', 'fingerprint')}
        return error_response(str(e), 409, details={'missing_revocations': report})
    except ExternalCRLConflict as e:
        db.session.rollback()
        logger.info(f"External CRL refused for CA {ca_id}: {e}")
        return error_response(str(e), 409)
    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with its problem type (CA/Browser Forum mode included)
    except ValueError as e:
        db.session.rollback()
        logger.info(f"External CRL rejected for CA {ca_id}: {e}")
        return error_response(str(e), 400)
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to install external CRL on CA {ca_id}: {e}", exc_info=True)
        return error_response('Failed to install CRL', 500)

    data = crl_metadata.to_dict()
    data['caref'] = ca.refid
    # The managed CAs this CRL revoked for good, and those it lists on hold (#494)
    data.update(getattr(crl_metadata, 'ca_effects', None) or {'revoked_cas': 0, 'held_cas': 0})

    try:
        from websocket.emitters import on_crl_regenerated
        on_crl_regenerated(
            ca.id, ca.descr, data.get('next_update', ''), data.get('revoked_count', 0))
    except Exception:
        pass

    missing = getattr(crl_metadata, 'missing_report', None)
    data['missing_count'] = missing['count'] if missing else 0
    message = 'External CRL installed'
    if missing:
        message += (f". It does not list {missing['count']} revocation(s) known here: "
                    'clients accept these certificates until a CRL lists them.')
    data['unreadable_crls'] = getattr(crl_metadata, 'set_aside', 0)
    if data['unreadable_crls']:
        message += ('' if missing else '.') + (
            ' An earlier CRL could not be read: UCM does not know the revocations it alone listed.')
    return success_response(data=data, message=message)


@bp.route('/api/v2/cas/<int:ca_id>/crl/missing', methods=['GET'])
@require_auth(['read:crl'])
def missing_revocations(ca_id):
    """The final revocations the CRL served for the CA does not list: what to revoke on the machine
    that holds its key. ``format=csv`` answers a file. Without a CRL, or with ``all=true``, every
    revocation the next CRL must carry."""
    ca = db.session.get(CA, ca_id)
    if not ca or not ca.crt:
        return error_response('CA not found', 404)
    from services.crl.content import missing_from_served_crl, served_row, unlisted_revocations
    from services.crl.missing import SHOWN, as_csv, describe
    row = served_row(ca.id)
    every = row is None or request.args.get('all') in ('true', '1')
    missing = unlisted_revocations(ca, {}) if every else missing_from_served_crl(ca, row)
    if request.args.get('format') == 'csv':
        return Response(as_csv(describe(ca, missing)), mimetype='text/csv', headers={
            'Content-Disposition': content_disposition(f'{ca.descr}-revocations-to-publish.csv')})
    return success_response(data={
        'ca_id': ca.id, 'count': len(missing), 'crl_number': row.crl_number if row is not None else None,
        'items': describe(ca, missing[:SHOWN])})


@bp.route('/api/v2/cas/<int:ca_id>/renew-csr', methods=['POST'])
@require_auth(['write:cas'])
def renew_ca_csr(ca_id):
    """Re-issue a CA CSR from the existing key (same-key renewal)."""
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    if not ca.has_private_key:
        return error_response('CA has no private key', 400)
    if ca.offline:
        return error_response('CA is offline; restore it before renewing', 409)
    if ca.revoked:
        return error_response('CA is revoked; a revoked CA is not renewed', 409)

    data, refused = optional_json_object()
    if refused:
        return refused
    digest = data.get('digest')
    if digest is not None and digest not in ('sha256', 'sha384', 'sha512'):
        return error_response('digest must be one of sha256, sha384, sha512', 400)
    notices = []
    try:
        public_key = ca_public_key(ca)
    except Exception:  # an unreadable key leaves the digest as requested
        public_key = None
    if digest is not None and public_key is not None and not key_algorithms.needs_digest(public_key):
        notices.append(notices_mod.digest_ignored(digest, key_algorithms.label_for_public_key(public_key)))
        digest = None

    username = _actor_username()
    try:
        CAService.regenerate_ca_csr(ca, digest=digest, username=username, refuse_revoked=True)
    except compromised_keys.CompromisedKey as e:
        db.session.rollback()
        return error_response(compromised_keys.told(e), 409, compromised_keys.named(e),
                              problem_type=compromised_keys.PROBLEM_TYPE)
    except ImportConflict as e:
        db.session.rollback()
        return error_response(str(e), 409, e.details, problem_type=e.problem_type)
    except ValueError as e:
        db.session.rollback()
        logger.info(f"CSR renewal refused for CA {ca_id}: {e}")
        return error_response(str(e), 400)
    except Exception as e:
        db.session.rollback()
        if is_deadlock(e):
            return error_response(DEADLOCK_RETRY, 409)
        logger.error(f"Failed to renew CSR for CA {ca_id}: {e}", exc_info=True)
        return error_response('Failed to generate CSR', 500)

    ca_dict = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca_dict, actor=username, changes={'csr': 'renewed'})

    return success_response(
        data=ca_dict,
        message='CSR generated: download and submit it to the external CA',
        meta=notices_mod.meta_with_notices(notices),
    )
