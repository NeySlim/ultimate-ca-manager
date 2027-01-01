"""
Certificates Bulk Operations Routes
/api/v2/certificates/bulk/* - Bulk revoke, renew, delete, export
"""

import base64
import logging
from flask import request, g, Response
from auth.ca_scope import RELATED_OUT_OF_SCOPE, certificate_for, covers_certificate, scope_of
from auth.unified import require_auth
from sqlalchemy import or_

from models import db, Certificate
from utils.cert_status import issued_certificates
from utils.p7b import p7b_from_pems
from utils.export_pems import readable_pems, skipped_headers, nothing_readable
from utils.delivered_chain import without_chain
from services.cert_service import CertificateService
from services.cert import same_key, versions
from services.cert.renewal import (
    RenewalError, check_renewable, renew_certificate_in_place, renewal_partner,
)
from services.msca.propagation import propagate_revocation, PROPAGATED
from services.acme.upstream_revocation import (
    NOT_ACME as ACME_NOT_ACME, REVOKED as ACME_REVOKED, propagate_acme_revocation, related_untold)
from services.approval_gate import PairApprovalConflict, RevocationHeld, queue_revocation, renewal_choice
from services.cert.related_pair import revocation_partner
from api.v2.certificates.cert_lifecycle import _related_choice_refusal
from utils.export_options import json_boolean
from services.audit_service import AuditService
from services.code_signing import journal
from services.compromised_keys import told
from services.deletion_blockers import (
    MAX_EXPORT_IDS, certificate_deletion_blockers, first_blocker, parse_bulk_ids,
)
from utils.response import success_response, error_response
from utils.datetime_utils import utc_now
from utils.revocation_reasons import normalize_revocation_reason, invalid_reason_message, revocable
from . import bp
from fips_mode import FipsRestricted

logger = logging.getLogger(__name__)


def _in_scope(cert_id, perm):
    """``(certificate, None)`` when ``perm`` reaches it, else ``(None, error)``: an id the caller
    cannot read fails as an absent one, so a batch never tells which ids exist elsewhere."""
    from auth.ca_scope import OutOfScope
    try:
        return certificate_for(cert_id, perm), None
    except OutOfScope as refused:
        return None, ('Not found' if refused.status == 404 else refused.message)


@bp.route('/api/v2/certificates/bulk/revoke', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def bulk_revoke_certificates():
    """Bulk revoke certificates"""

    ids, ids_error = parse_bulk_ids(request.get_json())
    if ids_error:
        return ids_error
    data = request.get_json()
    reason = normalize_revocation_reason(data.get('reason', 'unspecified'))
    if reason is None:
        return error_response(invalid_reason_message(data.get('reason')), 400)
    try:
        revoke_related = json_boolean(data, 'revoke_related', True)
    except ValueError as e:
        return error_response(str(e), 400)
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'

    results = {'success': [], 'failed': []}
    # Members of a related pair revoked with the other one earlier in the batch
    revoked_with_pair = set()
    # Partners covered by a request queued earlier in the batch: id -> that pending entry
    queued_with_pair = {}
    # A certificate issued through a Microsoft CA connection has no caref, so
    # UCM publishes neither a CRL entry nor an OCSP answer for it: the
    # Windows CA is the only place its revocation can become visible. The
    # single-certificate route carries it there and this one did not, so a
    # bulk revoke left such a certificate valid to every relying party.
    msca_local_only = []
    # Same for a certificate obtained over ACME: its CA publishes its status
    acme_local_only = []
    # What became of the earlier certificates of each
    previous_outcome = []
    for cert_id in ids:
        try:
            if cert_id in queued_with_pair:
                results['pending_approval'].append(dict(queued_with_pair[cert_id], id=cert_id))
                continue
            cert, refused = _in_scope(cert_id, 'write:certificates')
            if refused:
                results['failed'].append({'id': cert_id, 'error': refused})
                continue
            if not revocable(cert, reason):
                if cert_id in revoked_with_pair:
                    results['success'].append(cert_id)
                else:
                    results['failed'].append({'id': cert_id, 'error': 'Already revoked'})
                continue
            partner = revocation_partner(cert)
            partner_id = partner.id if partner is not None and revocable(partner, reason) else None
            refusal = _related_choice_refusal(cert, partner_id, revoke_related)
            if refusal is not None:
                results['failed'].append({'id': cert_id, 'error': refusal[0]})
                continue
            if revoke_related and partner_id and not covers_certificate(partner, 'write:certificates'):
                results['failed'].append({'id': cert_id, 'error': RELATED_OUT_OF_SCOPE})
                continue
            try:
                policy, approval = queue_revocation(
                    g.current_user, cert, reason=reason,
                    partner=partner if revoke_related and partner_id else None)
            except Exception as e:
                db.session.rollback()
                logger.error(f"Policy evaluation failed for revocation of {cert_id}: {e}", exc_info=True)
                results['failed'].append({'id': cert_id, 'error': 'Policy evaluation failed'})
                continue
            if approval is not None:
                results.setdefault('pending_approval', []).append(
                    {'id': cert_id, 'approval_id': approval.id, 'policy_name': policy.name})
                if revoke_related and partner_id:
                    queued_with_pair[partner_id] = results['pending_approval'][-1]
                continue
            related_acme = []
            cert = CertificateService.revoke_certificate(
                cert_id=cert_id, reason=reason, username=username, revoke_related=revoke_related,
                related_acme=related_acme, previous_outcome=previous_outcome)
            # Its earlier certificates fell with it: one of them later in the batch is done
            revoked_with_pair.update(v.id for v in versions.versions_of(cert_id) if v.revoked)
            acme_local_only.extend(pid for pid, _o, _d in related_untold(related_acme))
            if revoke_related and partner_id:
                left = db.session.get(Certificate, partner_id)
                if left is None or not revocable(left, reason):
                    revoked_with_pair.add(partner_id)
                else:
                    results.setdefault('related_not_revoked', []).append(partner_id)
            if cert is not None and cert.source == 'msca':
                outcome, _detail = propagate_revocation(cert, reason)
                if outcome != PROPAGATED:
                    msca_local_only.append(cert_id)
            elif cert is not None and propagate_acme_revocation(cert, reason)[0] not in (
                    ACME_REVOKED, ACME_NOT_ACME):
                acme_local_only.append(cert_id)
            results['success'].append(cert_id)
        except Exception as e:
            logger.error(f"Bulk revoke failed for cert {cert_id}: {e}")
            results['failed'].append({'id': cert_id, 'error': 'Revocation failed'})

    if msca_local_only:
        # Reported, not counted as a failure: the certificate *is* revoked in
        # UCM. The operator still has to revoke it on the Windows CA.
        results['msca_local_only'] = msca_local_only
    if acme_local_only:
        results['acme_local_only'] = acme_local_only

    unpublished = _unpublished(results['success'])
    if unpublished:
        results['unpublished'] = unpublished

    results.update({field: rows for field, rows in versions.outcome_fields(previous_outcome).items() if rows})
    # Asked once the batch is over: what it revoked further on is not left valid
    left = same_key.still_valid(results['success'])
    if left:
        results['same_key_certificates'] = left
    signed = journal.reach([*results['success'], *(vid for vid, _serial, revoked in previous_outcome if revoked)])
    if signed:
        results['code_signatures'] = signed

    AuditService.log_action(
        action='certificates_bulk_revoked',
        resource_type='certificate',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f'{len(results["success"])} certificates',
        details=f'Bulk revoked {len(results["success"])} certificates (reason: {reason})',
        success=True
    )

    message = f'{len(results["success"])} certificates revoked'
    if unpublished:
        message += ''.join(f'. {len(group["ids"])} not published: {group["message"]}' for group in unpublished)
    message = message.rstrip('.') + versions.outcome_sentence(
        {field: rows for field, rows in results.items() if field != 'previous_revoked'}) + same_key.sentence(left) + journal.reach_sentence(signed)
    return success_response(data=results, message=message)


def _unpublished(cert_ids):
    """The revoked certificates clients do not all learn of yet, one entry per CA and state."""
    from services.revocation_publication import publication_of_certificate
    groups, memo = {}, {}
    for cert_id in cert_ids:
        cert = db.session.get(Certificate, cert_id)
        publication = publication_of_certificate(cert, memo) if cert is not None else None
        if publication is not None and not publication.reaches_clients:
            key = publication.ca.id, publication.status, publication.cause
            groups.setdefault(key, {**publication.to_dict(), 'ids': []})['ids'].append(cert_id)
    return list(groups.values())


@bp.route('/api/v2/certificates/bulk/renew', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def bulk_renew_certificates():
    """Bulk renew certificates"""

    ids, ids_error = parse_bulk_ids(request.get_json())
    if ids_error:
        return ids_error
    data = request.get_json()
    # Refused rather than ignored: a bulk renewal keeps each certificate's duration
    if isinstance(data, dict) and any(data.get(k) not in (None, '') for k in ('validity_days', 'validity_seconds')):
        return error_response('Bulk renewal keeps each certificate\'s duration; '
                              'renew a single certificate to choose one', 400)
    try:
        old_certificate = versions.parse_choice(data)
    except ValueError as e:
        return error_response(str(e), 400)
    results = {'success': [], 'failed': []}
    from api.v2.certificates.cert_renew import _actor, _approval_for_renewal
    username, actor_user_id = _actor()
    # Replaced certificates revoked at once: one CRL for each CA they name, after the loop
    revoked_ids = []
    # Members of a related pair renewed with the other one earlier in the batch
    renewed_with_pair = set()
    # Partners covered by a request queued earlier in the batch: id -> that pending entry
    queued_with_pair = {}

    for cert_id in ids:
        try:
            if cert_id in renewed_with_pair:
                results['success'].append(cert_id)
                continue
            if cert_id in queued_with_pair:
                results['pending_approval'].append(dict(queued_with_pair[cert_id], id=cert_id))
                continue
            cert, refused = _in_scope(cert_id, 'write:certificates')
            if refused:
                results['failed'].append({'id': cert_id, 'error': refused})
                continue
            check_renewable(cert, 'bulk')  # RenewalError → reported per item below
            partner = renewal_partner(cert)
            if partner is not None and not covers_certificate(partner, 'write:certificates'):
                results['failed'].append({'id': cert_id, 'error': RELATED_OUT_OF_SCOPE})
                continue
            try:
                choice, _held = renewal_choice(g.current_user, cert, old_certificate, partner)
                policy, approval = _approval_for_renewal(g.current_user, cert, data, old_certificate=choice)
            except (PairApprovalConflict, RevocationHeld) as e:
                results['failed'].append({'id': cert_id, 'error': str(e)})
                continue
            except RenewalError:  # the pair could not be read: reported per item below
                raise
            except Exception as e:
                db.session.rollback()
                logger.error(f"Policy evaluation failed for renewal of {cert_id}: {e}", exc_info=True)
                results['failed'].append({'id': cert_id, 'error': 'Policy evaluation failed'})
                continue
            if approval is not None:
                results.setdefault('pending_approval', []).append(
                    {'id': cert_id, 'approval_id': approval.id, 'policy_name': policy.name})
                partner = renewal_partner(cert)
                if partner is not None:
                    queued_with_pair[partner.id] = results['pending_approval'][-1]
                continue
            outcome = renew_certificate_in_place(
                cert, username=username, actor_user_id=actor_user_id, rekey=True,
                regenerate_crl=False, trigger='bulk', old_certificate=choice)
            results['success'].append(cert_id)
            if outcome.get('notices'):
                results.setdefault('notices', []).append({'id': cert_id, 'notices': outcome['notices']})
            for done in [outcome] + list(outcome.get('related') or []):
                renewed_with_pair.add(done['cert_id'])
            revoked_ids += outcome['revoked_versions']
        except RenewalError as refusal:
            db.session.rollback()
            logger.info("Bulk renewal of certificate %s refused: %s", cert_id, refusal.message)
            results['failed'].append({'id': cert_id, 'error': refusal.message})
        except FipsRestricted as refusal:  # the CA/Browser Forum mode's text names each requirement
            db.session.rollback()
            logger.info("Bulk renewal of certificate %s refused: %s", cert_id, refusal)
            results['failed'].append({'id': cert_id, 'error': told(refusal)})
        except Exception as e:
            db.session.rollback()
            logger.error("Bulk renewal of certificate %s failed: %s", cert_id, e, exc_info=True)
            results['failed'].append({'id': cert_id, 'error': 'Renewal failed'})

    versions.publish_crls(revoked_ids, username)

    AuditService.log_action(
        action='certificates_bulk_renewed',
        resource_type='certificate',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f'{len(results["success"])} certificates',
        details=f'Bulk renewed {len(results["success"])} certificates',
        success=True
    )

    return success_response(data=results, message=f'{len(results["success"])} certificates renewed')


@bp.route('/api/v2/certificates/bulk/delete', methods=['POST'])
@require_auth(['delete:certificates'], ca_scoped=True)
def bulk_delete_certificates():
    """Bulk delete certificates"""

    ids, err = parse_bulk_ids(request.get_json())
    if err:
        return err
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'
    results = {'success': [], 'failed': []}
    # Whether each CA publishes, asked once per CA
    published = {}

    for cert_id in ids:
        try:
            cert, refused = _in_scope(cert_id, 'delete:certificates')
            if refused:
                results['failed'].append({'id': cert_id, 'error': refused})
                continue

            blocker = first_blocker(certificate_deletion_blockers(cert, published))
            if blocker:
                results['failed'].append({'id': cert_id, 'error': blocker.brief})
            # Delegate to the service so cert/key/csr files on disk are
            # unlinked along with the DB row instead of leaving them orphaned.
            elif CertificateService.delete_certificate(cert_id=cert_id, username=username):
                results['success'].append(cert_id)
            else:
                results['failed'].append({'id': cert_id, 'error': 'Deletion failed'})
        except Exception as e:
            db.session.rollback()
            logger.error(f"Bulk delete failed for cert {cert_id}: {e}")
            results['failed'].append({'id': cert_id, 'error': 'Deletion failed'})

    AuditService.log_action(
        action='certificates_bulk_deleted',
        resource_type='certificate',
        resource_id=','.join(str(i) for i in results['success']),
        resource_name=f'{len(results["success"])} certificates',
        details=f'Bulk deleted {len(results["success"])} certificates',
        success=True
    )

    return success_response(data=results, message=f'{len(results["success"])} certificates deleted')


@bp.route('/api/v2/certificates/bulk/export', methods=['POST'])
@require_auth(['read:certificates'], ca_scoped=True)
def bulk_export_certificates():
    """Export selected certificates"""

    ids, ids_error = parse_bulk_ids(request.get_json(), MAX_EXPORT_IDS)
    if ids_error:
        return ids_error
    data = request.get_json()
    try:
        told, refused = without_chain(data)
    except ValueError as exc:
        return error_response(str(exc), 400)
    if refused:
        return refused

    export_format = data.get('format', 'pem').lower()
    # An id outside the caller's CAs is absent, as an id that names nothing
    certs = issued_certificates(
        Certificate.query.filter(Certificate.id.in_(ids)), scope=scope_of('read:certificates'), versions=True
    ).with_entities(Certificate.id, Certificate.crt).all()

    if not certs:
        return error_response('No certificates found', 404)

    if export_format not in ('pem', 'pkcs7', 'p7b'):
        return error_response('Supported formats: pem, p7b', 400)
    try:
        pems, skipped = readable_pems((c.id, c.crt) for c in certs)
        if not pems:
            return nothing_readable(skipped)
        headers = {**skipped_headers(skipped), **told}
        headers['X-Exported-Count'] = str(len(pems))
        if export_format == 'pem':
            headers['Content-Disposition'] = 'attachment; filename="certificates.pem"'
            return Response(b''.join(p if p.endswith(b'\n') else p + b'\n' for p in pems),
                            mimetype='application/x-pem-file', headers=headers)
        headers['Content-Disposition'] = 'attachment; filename="certificates.p7b"'
        return Response(p7b_from_pems(pems), mimetype='application/x-pkcs7-certificates', headers=headers)
    except Exception as e:
        logger.error(f"Bulk export failed: {e}")
        return error_response('Export failed', 500)
