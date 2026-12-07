"""
CA private key import (#348).

A CA created by signing an external request holds only its certificate: its
key lives on the system that made the request. Such a CA cannot sign, publish
a CRL or be taken offline until its key is imported here.
"""

from . import bp
from flask import request, g
from fips_mode import FipsRestricted
import base64
import logging

from cryptography import x509

from auth.unified import require_auth
from utils.db_transaction import safe_commit
from utils.response import success_response, error_response
from utils.cert_issuer import private_key_matches
from utils.key_type import weak_ca_key_refusal
from services.import_service import KeyPasswordError, load_import_private_key, lock_ca_row
from utils.key_codec import MalformedKey, private_key_to_pem, refuse_eddsa_key
from utils.algorithm_refusal import UnsupportedForKeyAlgorithm
from services.audit_service import AuditService
from models import CA, db
from security.encryption import encrypt_private_key

logger = logging.getLogger(__name__)


@bp.route('/api/v2/cas/<int:ca_id>/key', methods=['POST'])
@require_auth(['write:cas'])
def import_ca_private_key(ca_id):
    """Attach a private key to a CA that holds only its certificate.

    Body (JSON): ``{key: PEM or base64 PEM, passphrase: optional}``.
    The key must be the certificate's own.
    """
    ca = db.session.get(CA, ca_id)
    if not ca:
        return error_response('CA not found', 404)
    if ca.is_pending:
        return error_response('A pending CA already holds its own key; install its certificate instead', 409)
    if ca.hsm_key_id:
        return error_response('CA key lives in an HSM', 400)
    if ca.offline:
        # The key of an offline CA comes back through its restore flow (with
        # the exported key file or the password), never through an import
        # that would leave the CA marked offline with a usable key
        return error_response('CA is offline: restore it with its exported key file or password '
                              'instead of importing a key', 409)
    if ca.prv:
        return error_response('CA already has a private key', 400)

    data = request.get_json(silent=True) or {}
    key_data = (data.get('key') or '').strip()
    if not key_data:
        return error_response('Private key is required', 400)
    passphrase = data.get('passphrase')
    if not key_data.startswith('-----BEGIN'):
        try:
            key_data = base64.b64decode(key_data).decode('utf-8')
        except Exception:
            return error_response('Invalid key format - must be PEM or base64-encoded PEM', 400)
    if 'PRIVATE KEY' not in key_data:
        return error_response('Invalid private key format', 400)
    # FIPS mode: an EdDSA key is refused by name before the provider fails to load it
    refuse_eddsa_key(key_data.encode('utf-8'), f"CA '{ca.descr}'")
    try:
        private_key = load_import_private_key(key_data.encode('utf-8'), passphrase)
    except UnsupportedForKeyAlgorithm:
        raise
    except (MalformedKey, KeyPasswordError) as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.warning(f"CA {ca_id} key import: invalid key: {e}")
        return error_response('Invalid private key format', 400)
    matched_crt = ca.crt
    try:
        cert = x509.load_pem_x509_certificate(base64.b64decode(matched_crt))
    except Exception:
        return error_response('CA certificate could not be parsed', 400)
    if not private_key_matches(private_key, cert):
        return error_response('Private key does not match the CA certificate', 400)

    weak = weak_ca_key_refusal(private_key)
    if weak:
        return error_response(weak, 400)

    # The CA is read again under its row lock: an HSM key attached meanwhile keeps the CA
    ca = lock_ca_row(ca_id)
    if ca is None:
        db.session.rollback()
        return error_response('CA not found', 404)
    if ca.hsm_key_id:
        db.session.rollback()
        return error_response('CA key lives in an HSM', 400)
    if ca.prv:
        db.session.rollback()
        return error_response('CA already has a private key', 400)
    if ca.crt != matched_crt:
        # The key was matched against a certificate the CA no longer holds
        db.session.rollback()
        return error_response('The CA certificate changed during the key import; import the key again', 409)
    key_pem = private_key_to_pem(private_key)
    ca.prv = encrypt_private_key(base64.b64encode(key_pem).decode('utf-8'))
    from services.cabf import activation as cabf_activation
    try:
        cabf_activation.key_arrived(ca, had_key=False)
    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with the CA/Browser Forum problem type
    ok, err = safe_commit(logger, "Failed to import CA private key")
    if not ok:
        return err
    try:
        from services.ca.helpers import save_ca_key_file
        save_ca_key_file(ca, key_pem)
    except Exception as e:
        logger.warning(f"CA {ca_id} key file not written: {e}")

    username = getattr(getattr(g, 'current_user', None), 'username', None) or 'system'
    AuditService.log_action(
        action='ca_key_imported', resource_type='ca', resource_id=ca.id,
        resource_name=ca.descr, details=f'Private key imported for CA: {ca.descr}', success=True,
    )
    ca_dict = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca_dict, actor=username, changes={'private_key': 'imported'})
    from utils.signing_ca import signing_ca_problem
    problem = signing_ca_problem(ca)
    message = (f'Private key imported; the CA still cannot sign: {problem}' if problem
               else f'Private key imported; CA "{ca_dict["descr"]}" can now sign')
    return success_response(data=ca_dict, message=message)


def _hsm_attach_refusal():
    """403 unless the caller may also read the HSM inventory, as binding a new CA to a key requires."""
    from auth.unified import has_permission
    if has_permission('read:hsm', getattr(g, 'permissions', None) or []):
        return None
    return error_response('Attaching an HSM key to a CA requires the read:hsm permission', 403)


@bp.route('/api/v2/cas/<int:ca_id>/hsm-keys', methods=['GET'])
@require_auth(['write:cas'])
def list_ca_hsm_keys(ca_id):
    """Keys of an HSM provider whose public key is this keyless CA's (#458). Query: ``provider_id``."""
    from services.hsm.ca_key_attach import AttachRefused, compatible_keys
    refusal = _hsm_attach_refusal()
    if refusal:
        return refusal
    provider_id = request.args.get('provider_id', type=int)
    if provider_id is None:
        return error_response('provider_id must be an integer', 400)
    try:
        keys = compatible_keys(db.session.get(CA, ca_id), provider_id)
    except AttachRefused as e:
        return error_response(str(e), e.status)
    return success_response(data={'keys': keys})


@bp.route('/api/v2/cas/<int:ca_id>/hsm-key', methods=['POST'])
@require_auth(['write:cas'])
def attach_ca_hsm_key(ca_id):
    """Attach a key an HSM holds to a CA that holds only its certificate (#458).

    Body (JSON): ``{provider_id, key_identifier}``. The key must be the certificate's own and sign for it.
    """
    from services.hsm.ca_key_attach import AttachRefused, attach
    from services.hsm.key_binding import HsmKeyBound
    refusal = _hsm_attach_refusal()
    if refusal:
        return refusal
    data = request.get_json(silent=True) or {}
    provider_id = data.get('provider_id')
    if not isinstance(provider_id, int) or isinstance(provider_id, bool):
        return error_response('provider_id must be an integer', 400)
    key_identifier = data.get('key_identifier')
    if not isinstance(key_identifier, str) or not key_identifier.strip():
        return error_response('key_identifier is required', 400)
    try:
        ca, key_row = attach(ca_id, provider_id, key_identifier)
    except AttachRefused as e:
        db.session.rollback()
        return error_response(str(e), e.status)
    except HsmKeyBound as e:
        db.session.rollback()
        return error_response(str(e), 409)

    username = getattr(getattr(g, 'current_user', None), 'username', None) or 'system'
    provider_name = key_row.provider.name if key_row.provider else ''
    AuditService.log_action(
        action='ca_hsm_key_attached', resource_type='ca', resource_id=ca.id, resource_name=ca.descr,
        details=(f"HSM key '{key_row.label}' ({key_row.key_identifier}, {key_row.algorithm}) on provider "
                 f"'{provider_name}' attached to CA: {ca.descr}"), success=True,
    )
    ca_dict = ca.to_dict()
    from services.webhook_service import emit_ca_updated
    emit_ca_updated(ca_dict, actor=username, changes={'private_key': 'hsm_attached'})
    from utils.signing_ca import signing_ca_problem
    problem = signing_ca_problem(ca)
    message = (f'HSM key attached; the CA still cannot sign: {problem}' if problem
               else f'HSM key attached; CA "{ca_dict["descr"]}" can now sign')
    return success_response(data=ca_dict, message=message)
