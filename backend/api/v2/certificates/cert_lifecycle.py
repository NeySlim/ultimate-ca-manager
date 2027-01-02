"""Certificate lifecycle routes (delete, revoke, unhold)"""
import logging
from datetime import datetime, timedelta
from typing import NamedTuple
from flask import request, g
from sqlalchemy import func
from auth.ca_scope import RELATED_OUT_OF_SCOPE, certificate_for, covers_certificate, with_readable_related
from auth.unified import require_auth
from utils.datetime_utils import to_naive_utc, utc_now
from utils.serial_format import serial_to_hex
from utils.response import success_response, error_response, no_content_response
from models import Certificate, CA, db
from utils.revocation_reasons import normalize_revocation_reason, invalid_reason_message, revocable, HOLD_REASONS
from services.cert_service import CertificateService
from services.approval_names import comment_error
from services.approval_gate import approval_payload, queue_revocation, revocation_policy_for
from services.cert.related_pair import revocation_partner, unhold_partner
from utils.export_options import json_boolean
from services.deletion_blockers import certificate_deletion_blockers, first_blocker
from services.ocsp_service import OCSPService
from services.acme.upstream_revocation import (
    REVOKED_MESSAGE, propagate_acme_revocation, revocation_answer, with_related_answer)
from services.audit_service import AuditService
from services.notification_service import NotificationService
from websocket.emitters import on_certificate_revoked, on_certificate_deleted
from . import bp

logger = logging.getLogger(__name__)


@bp.route('/api/v2/certificates/<int:cert_id>', methods=['DELETE'])
@require_auth(['delete:certificates'], ca_scoped=True)
def delete_certificate(cert_id):
    """Delete certificate"""

    cert = certificate_for(cert_id, 'delete:certificates')

    cert_name = cert.descr or f'Certificate #{cert_id}'

    blocker = first_blocker(certificate_deletion_blockers(cert))
    if blocker:
        return error_response(blocker.message, blocker.status)
    try:
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'
        # Delegate to the service so cert/key/csr files on disk are unlinked
        # along with the DB row instead of leaving them orphaned (audit log
        # and webhook are emitted by the service itself).
        if not CertificateService.delete_certificate(cert_id=cert_id, username=username):
            return error_response('Failed to delete certificate', 500)

        return no_content_response()
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete certificate {cert_name}: {e}")
        return error_response('Failed to delete certificate', 500)


@bp.route('/api/v2/certificates/<int:cert_id>/revoke', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def revoke_certificate(cert_id):
    """Revoke certificate"""

    data = request.json
    if not isinstance(data, dict):
        return error_response('Request body must be a JSON object', 400)
    refused = comment_error(data)
    if refused:
        return error_response(refused, 400)
    reason = data.get('reason', 'unspecified') if data else 'unspecified'
    # RFC 5280 reason names only, stored in canonical spelling (#334)
    canonical = normalize_revocation_reason(reason)
    if canonical is None:
        return error_response(invalid_reason_message(reason), 400)
    reason = canonical
    invalidity_raw = None
    if data:
        invalidity_raw = data.get('invalidity_date') or data.get('invalidity_at')

    invalidity_at = None
    if invalidity_raw:
        try:
            raw = str(invalidity_raw).strip().replace('Z', '+00:00')
            invalidity_at = to_naive_utc(datetime.fromisoformat(raw))
        except (ValueError, TypeError, OverflowError) as e:
            return error_response(f'Invalid invalidity_date: {e}', 400)
        # RFC 5280 §5.3.2 — invalidityDate is a past compromise/invalidity
        # time; a future date is always a client error (allow 5 min skew).
        if invalidity_at > utc_now() + timedelta(minutes=5):
            return error_response('invalidity_date cannot be in the future', 400)

    cert = certificate_for(cert_id, 'write:certificates')

    if not revocable(cert, reason):
        return error_response('Certificate already revoked', 400)
    # Before a policy queues it: the issuing CA's CA/Browser Forum mode refuses it (BR 7.2.2)
    from services.cabf.revocation import refuse_reason
    refuse_reason(CA.query.filter_by(refid=cert.caref).first() if cert.caref else None, reason)

    # The other member of a related pair falls with it unless the request says otherwise
    try:
        revoke_related = json_boolean(data or {}, 'revoke_related', True)
        revoke_previous = json_boolean(data or {}, 'revoke_previous', True)
    except ValueError as e:
        return error_response(str(e), 400)
    partner = revocation_partner(cert)
    partner_id = partner.id if partner is not None and revocable(partner, reason) else None
    refusal = (_related_choice_refusal(cert, partner_id, revoke_related)
               or _previous_choice_refusal(cert, revoke_previous))
    if refusal:
        return error_response(*refusal)
    # A pair across two CAs falls only when the caller may revoke both
    if revoke_related and partner_id and not covers_certificate(partner, 'write:certificates'):
        return error_response(RELATED_OUT_OF_SCOPE, 403)

    # A policy that requires approval for revoking either member queues the
    # request (administrators bypass); fail closed on any evaluation error
    try:
        policy, approval = queue_revocation(
            g.current_user, cert, reason=reason, invalidity_at=invalidity_at,
            comment=(data or {}).get('approval_comment'),
            partner=partner if revoke_related and partner_id else None)
    except Exception as e:
        logger.error(f"Policy evaluation failed for revocation of {cert_id}: {e}", exc_info=True)
        return error_response('Policy evaluation failed; the certificate was not revoked', 500)
    if approval is not None:
        return success_response(data=approval_payload(policy, approval),
                                message='Certificate revocation submitted for approval')

    try:
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'

        # Revoke using service — the service emits a single lifecycle event
        # that the bus fans out to webhook + email + WebSocket subscribers.
        related_acme, previous_outcome = [], []
        cert = CertificateService.revoke_certificate(
            cert_id=cert_id,
            reason=reason,
            username=username,
            invalidity_at=invalidity_at,
            revoke_related=revoke_related,
            related_acme=related_acme,
            revoke_previous=revoke_previous,
            previous_outcome=previous_outcome,
        )
        beside = told_beside(cert_id, previous_outcome)

        # A cert issued through a Microsoft CA connection: try to propagate the
        # revocation to the Windows CA via the WinRM admin channel if one is
        # configured. Web Enrollment (/certsrv) itself has no revocation
        # endpoint, so without the admin channel the revocation stays local.
        if cert.source == 'msca':
            return _revoke_msca_on_ca(cert, reason, beside)

        # Obtained over ACME: only the issuing CA's answer reaches relying parties
        acme_outcome, acme_detail = propagate_acme_revocation(cert, reason)
        cert_dict = with_readable_related(cert, cert.to_dict())
        partner = db.session.get(Certificate, partner_id) if revoke_related and partner_id else None
        from services.revocation_publication import as_data, publication_of_certificate, with_publication
        publication = publication_of_certificate(cert)
        cert_dict['revocation_publication'] = as_data(publication)
        cert_dict.update(beside.fields)
        message = with_publication(REVOKED_MESSAGE, publication, 'Certificate revoked in UCM')
        if cert.no_rev_avail:
            from services.cert.local_revocation import responder_answers
            message = NO_REV_AVAIL_ANSWERED if responder_answers(cert) else NO_REV_AVAIL_REVOKED
        if partner is not None and not revocable(partner, reason):
            cert_dict['related_revoked'] = partner_id
        elif partner is not None:
            # This one stays revoked; the other member's failure is said, not hidden
            cert_dict['related_not_revoked'] = partner_id
            message = with_publication('Certificate revoked', publication, 'Certificate revoked in UCM').rstrip('.')
            message += f'. Its related certificate #{partner_id} was not revoked, revoke it separately'
        answer = with_related_answer(revocation_answer(acme_outcome, acme_detail, message), related_acme)
        return success_response(data=cert_dict, **{**answer, 'message': beside.after(answer['message'])})
    except ValueError as e:
        logger.error(f"Certificate revocation validation error: {e}")
        return error_response('Validation failed', 400)
    except Exception as e:
        logger.error(f"Failed to revoke certificate: {e}")
        return error_response('Failed to revoke certificate', 500)


class Beside(NamedTuple):
    """What a revocation answers beside its certificate: the previous versions, and what stays valid on its key."""
    fields: dict
    text: str

    def after(self, message):
        return f"{message.rstrip('.')}{self.text}" if self.text else message


def told_beside(cert_id, previous_outcome) -> Beside:
    from services.cert import same_key, versions
    from services.code_signing import journal
    fields, left = versions.outcome_fields(previous_outcome), same_key.still_valid([cert_id])
    signed = journal.reach([cert_id, *(version_id for version_id, _serial, revoked in previous_outcome if revoked)])
    return Beside({**fields, 'same_key_certificates': left or None, 'code_signatures': signed},
                  versions.outcome_sentence(fields) + same_key.sentence(left) + journal.reach_sentence(signed))


# RFC 9608 §2: what a revocation of a noRevAvail certificate reaches (#477)
NO_REV_AVAIL_REVOKED = ('Certificate revoked in UCM only: it carries noRevAvail (RFC 9608), so no CRL lists '
                        'this revocation and it is not published')
# Under a CA UCM signs for, its responder still answers for the serial
NO_REV_AVAIL_ANSWERED = ('Certificate revoked: it carries noRevAvail (RFC 9608), so no CRL lists this revocation '
                         'and no OCSP pointer is published; the OCSP responder answers revoked if asked')


def _related_choice_refusal(cert, partner_id, revoke_related):
    """``(message, status)`` when keeping the other member cannot be honoured: an
    approved revocation takes the pair with it, so such a request is refused, not queued."""
    if revoke_related or not partner_id:
        return None
    return _whole_revocation_refusal(cert, 'both certificates of a related pair', 'revoke_related')


def _previous_choice_refusal(cert, revoke_previous):
    """The same for the earlier certificates of a renewed one."""
    from services.cert.versions import live_versions
    if revoke_previous or not live_versions(cert.id):
        return None
    return _whole_revocation_refusal(cert, 'its earlier certificates with it', 'revoke_previous')


def _whole_revocation_refusal(cert, what, option):
    if getattr(getattr(g, 'current_user', None), 'role', None) == 'admin':
        return None
    try:
        policy = revocation_policy_for(cert)
    except Exception as e:
        logger.error(f"Policy evaluation failed for revocation of {cert.id}: {e}", exc_info=True)
        return 'Policy evaluation failed; the certificate was not revoked', 500
    if policy is None:
        return None
    return (f'Policy "{policy.name}" requires approval, which revokes {what}; '
            f'request it with {option} left on', 400)


@bp.route('/api/v2/certificates/<int:cert_id>/versions', methods=['GET'])
@require_auth(['read:certificates'], ca_scoped=True)
def list_certificate_versions(cert_id):
    """The earlier certificates of a certificate renewed in place, latest first"""
    from services.cert.versions import describe, versions_of
    cert = certificate_for(cert_id, 'read:certificates')
    return success_response(data=[describe(v) for v in versions_of(cert.id)
                                  if covers_certificate(v, 'read:certificates')])


@bp.route('/api/v2/certificates/<int:cert_id>/planned-revocation', methods=['DELETE'])
@require_auth(['write:certificates'], ca_scoped=True)
def cancel_planned_revocation(cert_id):
    """Keep an earlier certificate until its end instead of revoking it when planned"""
    from services.cert.versions import cancel_planned_revocation as cancel, describe
    from utils.db_transaction import safe_commit
    certificate_for(cert_id, 'write:certificates')
    if not cancel(cert_id):
        db.session.rollback()
        return error_response('No revocation is planned for this certificate', 409)
    ok, err = safe_commit(logger, 'Failed to cancel the planned revocation')
    if not ok:
        return err
    cert = db.session.get(Certificate, cert_id)
    data, name = describe(cert), cert.descr or cert.refid
    AuditService.log_action(
        action='certificate_planned_revocation_cancelled', resource_type='certificate', resource_id=str(cert_id),
        resource_name=name, success=True,
        details=f'Planned revocation cancelled: serial {data["serial_number"]} stays valid until its end')
    return success_response(data=data, message='Planned revocation cancelled')


def _revoke_msca_on_ca(cert, reason, beside):
    """After a local msca revocation, propagate to the Windows CA if possible.

    The propagation itself is shared with the bulk route
    (``services/msca/propagation.py``); what stays here is turning its
    outcome into the response clients already read.
    """
    from services.msca.propagation import (
        propagate_revocation, PROPAGATED, CHANNEL_FAILED,
    )

    # Snapshotted before the propagation audits: that call commits the
    # session, which expires this instance (the bus/audit rule).
    cert_dict = {**with_readable_related(cert, cert.to_dict()), **beside.fields}
    outcome, detail = propagate_revocation(cert, reason)

    if outcome == CHANNEL_FAILED:
        return success_response(
            data=cert_dict,
            message=beside.after(
                'Certificate revoked in UCM, but propagating the revocation to '
                f'the Windows CA failed: {detail}. Revoke it on the CA manually.'
            ),
            meta={'msca_local_only': True, 'msca_ca_error': str(detail)[:300]}
        )

    if outcome != PROPAGATED:
        return success_response(
            data=cert_dict,
            message=beside.after(
                'Certificate revoked in UCM only, no Microsoft CA admin channel '
                'is configured, so the Windows CA was not notified. Enable the '
                'WinRM admin channel on the connection, or revoke it on the CA.'
            ),
            meta={'msca_local_only': True}
        )

    return success_response(
        data=cert_dict,
        message=beside.after('Certificate revoked in UCM and on the Microsoft CA'),
        meta={'msca_ca_revoked': True}
    )


LIFTABLE_ROW_REASONS = HOLD_REASONS + ('removeFromCRL',)


def _liftable_row(cert_id):
    """The row of ``cert_id`` while an unhold may write it: unrevoked, held or mid-lift."""
    from sqlalchemy import or_
    return Certificate.query.filter(
        Certificate.id == cert_id,
        or_(Certificate.revoked.is_(False), Certificate.revoked.is_(None),
            Certificate.revoke_reason.in_(LIFTABLE_ROW_REASONS)))


def _lift_holds(members, cas, serials):
    """Clear the members' holds and delete their hold records, or the 409 to answer (no commit).
    Records are locked before the rows, as the hourly pass and a revocation take them; a row is
    written only if still held or unrevoked, and a final record found under lock refuses."""
    from services.cert.issued_lookup import lock_serial_records, revocation_order
    from utils.cert_issuer import same_key_refids
    from utils.serial_format import canonical_serial
    from models import RevokedSerial

    targets = {m.id: (cas[m.id], serials[m.id]) for m in members
               if cas[m.id] is not None and serials[m.id] is not None}
    keys = {i: (set(same_key_refids(ca)), canonical_serial(serial)) for i, (ca, serial) in targets.items()}

    def records_of(member, locked):
        if member.id not in keys:
            return []
        refids, column = keys[member.id]
        return sorted((r for r in locked if r.caref in refids and r.serial_number == column),
                      key=revocation_order)
    lock_serial_records(targets.values())
    for member in members:
        if not _liftable_row(member.id).update(
                {'revoked': False, 'revoked_at': None, 'revoke_reason': None, 'invalidity_at': None},
                synchronize_session='fetch'):
            db.session.rollback()
            return _revoked_for_good(member, db.session.get(Certificate, member.id).revoke_reason)
    # Read again under the row's write lock: SQLite takes it only at the UPDATE above
    locked = lock_serial_records(targets.values())
    for member in members:
        records = records_of(member, locked)
        final = [r for r in records if r.revoke_reason not in HOLD_REASONS]
        if final:
            return _revoked_for_good(member, final[0].revoke_reason)
        if records:
            RevokedSerial.query.filter(RevokedSerial.id.in_([r.id for r in records])) \
                .delete(synchronize_session=False)
    return None


def _revoked_for_good(cert, reason):
    return error_response(
        f'Certificate "{cert.descr or cert.refid}" is revoked for good '
        f'({reason or "unspecified"}): its hold cannot be lifted', 409)


@bp.route('/api/v2/certificates/<int:cert_id>/unhold', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def unhold_certificate(cert_id):
    """Remove certificate hold (temporary revocation) and restore to valid status"""

    cert = certificate_for(cert_id, 'write:certificates')

    # A hold its record alone carries (row not yet aligned) lifts too, as OCSP and the CRL say it
    from services.cert.issued_lookup import effective_revocation
    if not cert.revoked and effective_revocation(cert) is None:
        return error_response('Certificate is not revoked', 400)

    # Only a suspension lifts: a final reason, on the row or on a record, is one 409 refusal
    if cert.revoked and cert.revoke_reason == 'removeFromCRL':
        from services.cert.issued_lookup import interrupted_lift
        if not interrupted_lift(cert):
            return error_response(
                f'Certificate "{cert.descr or cert.refid}" is revoked as removeFromCRL, '
                'not on hold: there is no hold to lift', 409)
    elif cert.revoked and cert.revoke_reason not in HOLD_REASONS:
        return _revoked_for_good(cert, cert.revoke_reason)

    # A body that is present is read strictly (400/415): an unreadable refusal must not lift the pair
    present = bool(request.get_data(cache=True))
    body = request.get_json() if present else None
    if present and not isinstance(body, dict):
        return error_response('Request body must be a JSON object', 400)
    try:
        unhold_related = json_boolean(body or {}, 'unhold_related', True)
    except ValueError as e:
        return error_response(str(e), 400)

    try:
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'

        # The other member of a related pair comes off hold with it unless the request says otherwise
        partner = unhold_partner(cert) if unhold_related else None
        if partner is not None and not covers_certificate(partner, 'write:certificates'):
            return error_response(RELATED_OUT_OF_SCOPE, 403)
        members = [cert] + ([partner] if partner is not None else [])
        # And the earlier certificates put on hold with either
        from services.cert.versions import held_with
        members += [v for m in members for v in held_with(m)]
        cas = {m.id: (CA.query.filter_by(refid=m.caref).first() if m.caref else None)
               for m in members}
        # Only a suspension lifts: a final revocation recorded for the serial stays
        from services.cert.issued_lookup import persisted_revocation
        from services.cert.local_revocation import listed_by_external_crl
        from services.cert.serial_resolution import resolve_record_serial
        serials = {m.id: resolve_record_serial(m) for m in members}
        for member in members:
            ca, serial = cas[member.id], serials[member.id]
            record = persisted_revocation(ca, serial) if ca is not None and serial is not None else None
            if record is not None and record.revoke_reason not in HOLD_REASONS:
                return _revoked_for_good(member, record.revoke_reason)
            if ca is not None and serial is not None and listed_by_external_crl(ca, serial):
                return error_response(
                    f'Certificate "{member.descr or member.refid}" is on hold in the CRL uploaded for its CA: '
                    'upload a newer CRL that no longer lists it to lift the hold', 409)

        # Each hold as it stands, before the removeFromCRL staging below
        helds = {m.id: ({field: getattr(m, field)
                         for field in ('revoked', 'revoked_at', 'revoke_reason', 'invalidity_at')},
                        m.serial_number, m.caref) for m in members}

        # RFC 5280 §5.3.1: stage removeFromCRL on every member, commit once, then
        # emit one delta per distinct CA so relying parties drop the entries.
        staged_cas = {}
        try:
            for member in members:
                member_ca = cas[member.id]
                if not (member_ca and member_ca.delta_crl_enabled and member_ca.cdp_enabled):
                    continue
                # A hold its record alone carries is listed from the row while the delta says
                # removeFromCRL; staged only over a hold, a final revocation made since stays.
                # The hold's own date is kept: OCSP and a full CRL answer it until the lift.
                if not _liftable_row(member.id).update(
                        {'revoked': True, 'revoke_reason': 'removeFromCRL',
                         'revoked_at': func.coalesce(Certificate.revoked_at, utc_now())},
                        synchronize_session='fetch'):
                    db.session.rollback()
                    return _revoked_for_good(member, db.session.get(Certificate, member.id).revoke_reason)
                staged_cas[member_ca.id] = member_ca
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to stage removeFromCRL before unhold: {e}")
            return error_response('Failed to remove certificate hold', 500)
        if staged_cas:
            try:
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                logger.error(f"Failed to stage removeFromCRL before unhold: {e}")
                _restore_holds(helds)
                return error_response('Failed to remove certificate hold', 500)
            from services.crl_service import CRLService
            for staged_ca in staged_cas.values():
                try:
                    CRLService.generate_delta_crl(staged_ca.id, username=username)
                except Exception as e:
                    # The full CRL regenerated below no longer lists the certificates
                    logger.warning(f"Failed to emit removeFromCRL delta before unhold: {e}")
            members = [db.session.get(Certificate, m.id) for m in members]
            cert = members[0]

        # The lifted holds and their revocation records go together or not at all
        try:
            refused = _lift_holds(members, cas, serials)
            if refused is not None:
                db.session.rollback()
                _restore_holds(helds)
                _regenerate_crls(staged_cas.values(), username, 'a refused unhold')
                return refused
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Failed to remove hold on certificate {cert_id}: {e}", exc_info=True)
            _restore_holds(helds)
            _regenerate_crls(staged_cas.values(), username, 'a failed unhold')
            return error_response('Failed to remove certificate hold', 500)

        # Audit log
        for member in members:
            AuditService.log_action(
                action='certificate_unheld',
                resource_type='certificate',
                resource_id=str(member.id),
                resource_name=member.descr or member.refid,
                details='Certificate hold removed, restored to valid status',
                success=True
            )

        _regenerate_crls({c.id: c for c in cas.values() if c}.values(), username, 'unhold')

        # Invalidate all per-algorithm OCSP cache entries (RFC 6960 §2.2).
        for member in members:
            member_ca = cas[member.id]
            if member.serial_number:
                OCSPService.invalidate_cached_responses(
                    member.serial_number, ca_id=member_ca.id if member_ca else None)
            # A delegated responder coming off hold signs again: the answers the
            # CA signed meanwhile carry the wrong identity (#347 review)
            for responder_ca_id in OCSPService.responder_cas_for_certificate(member.id):
                OCSPService.invalidate_ca_cache(responder_ca_id)

        # Snapshots first, the bus after the commit
        from services.webhook_service import emit_cert_unheld
        snapshots = [(m.to_dict(), m.caref) for m in members]
        for snapshot, caref in snapshots:
            emit_cert_unheld(snapshot, ca_refid=caref, actor=username)

        # Propagate the unhold to the Windows CA if this cert came from an MS CA
        # with an admin channel (certutil unrevoke only lifts a certificateHold).
        if cert.source == 'msca':
            from services.msca_service import MicrosoftCAService, MSCAAdminChannelError
            from services.msca.propagation import find_msca_for_cert
            msca = find_msca_for_cert(cert)
            if msca and MicrosoftCAService.admin_channel_available(msca):
                try:
                    MicrosoftCAService.unrevoke_on_ca(msca, serial_to_hex(cert.serial_number))  # certutil reads hex
                    AuditService.log_action(
                        action='msca.unrevoke_on_ca',
                        resource_type='certificate',
                        resource_id=str(cert.id),
                        resource_name=cert.subject or cert.refid,
                        details=f"Hold lifted on Microsoft CA '{msca.name}'",
                        success=True,
                    )
                    return success_response(
                        data=_unhold_data(cert, partner),
                        message='Certificate hold removed in UCM and on the Microsoft CA',
                        meta={'msca_ca_unrevoked': True}
                    )
                except MSCAAdminChannelError as e:
                    logger.error(f"MS CA admin-channel unrevoke failed for cert {cert.id}: {e}")
                    return success_response(
                        data=_unhold_data(cert, partner),
                        message=(
                            'Certificate hold removed in UCM, but lifting it on the '
                            f'Windows CA failed: {e}. Unrevoke it on the CA manually.'
                        ),
                        meta={'msca_local_only': True, 'msca_ca_error': str(e)[:300]}
                    )

        return success_response(
            data=_unhold_data(cert, partner),
            message='Certificate hold removed successfully'
        )
    except Exception as e:
        logger.error(f"Failed to unhold certificate: {e}")
        return error_response('Failed to remove certificate hold', 500)


@bp.route('/api/v2/certificates/<int:cert_id>/lift-local-revocation', methods=['POST'])
@require_auth(['admin:system'])
def lift_local_revocation(cert_id):
    """Lift a revocation no CRL or OCSP answer ever carried (issue #450): every copy of the
    certificate valid again, its serial's records deleted. Administrators only, confirmed."""
    from services.cert.local_revocation import LiftRefused, lift_local_revocation as lift

    cert = db.session.get(Certificate, cert_id)
    if not cert:
        return error_response('Certificate not found', 404)
    body = request.get_json(silent=True) if request.get_data(cache=True) else {}
    if not isinstance(body, dict):
        return error_response('Request body must be a JSON object', 400)
    try:
        confirmed = json_boolean(body, 'confirm', False)
        acknowledged = json_boolean(body, 'acknowledge_unknown_publication', False)
    except ValueError as e:
        return error_response(str(e), 400)
    if not confirmed:
        return error_response('Lifting a local revocation must be confirmed (confirm: true)', 400)

    try:
        rows = lift(cert, acknowledge_unknown=acknowledged)
        lifted = [(row.id, row.descr or row.refid) for row in rows]
        db.session.commit()
    except LiftRefused as e:
        db.session.rollback()
        return error_response(e.message, e.status)
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to lift the local revocation of certificate {cert_id}: {e}", exc_info=True)
        return error_response('Failed to lift the local revocation', 500)

    for row_id, name in lifted:
        AuditService.log_action(
            action='certificate_local_revocation_lifted',
            resource_type='certificate',
            resource_id=str(row_id),
            resource_name=name,
            details=('Local revocation lifted (its CA publishes no CRL or OCSP answer in UCM); '
                     + ('publication unknown, risk acknowledged' if acknowledged else 'never published')),
            success=True,
        )
    from .cert_get import certificate_detail
    return success_response(data=certificate_detail(db.session.get(Certificate, cert_id)),
                            message='Local revocation lifted')


def _unhold_data(cert, partner):
    data = with_readable_related(cert, cert.to_dict())
    if partner is not None:
        data['related_unheld'] = partner.id
    return data


def _regenerate_crls(cas, username, after):
    """A fresh CRL (and delta) for each of ``cas``: after a refused or failed unhold, one that
    lists again the holds whose removeFromCRL delta was already published."""
    from services.crl_service import CRLService
    for member_ca in cas:
        try:
            CRLService.generate_crl(member_ca.id, username=username)
            logger.info(f"Regenerated CRL for CA {member_ca.id} after {after}")
        except Exception as e:
            logger.warning(f"Failed to regenerate CRL of CA {member_ca.id} after {after}: {e}")


def _restore_holds(helds):
    """Put the holds back as they were before a failed unhold (the delta staging
    may have committed removeFromCRL)."""
    for cert_id, (held, _serial, _caref) in helds.items():
        try:
            # Only over this unhold's own staging: a revocation made since stays
            Certificate.query.filter(Certificate.id == cert_id,
                                     Certificate.revoke_reason == 'removeFromCRL').update(
                held, synchronize_session=False)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"Certificate {cert_id}: hold not restored after a failed unhold: {e}")
