"""What scheduled auto-renewal could not renew: announced once, kept in sight until it is renewed.

A failure is the certificate's under the serial it carries: whoever renews it ends the failure.
"""
import logging

from models import AutoRenewalFailure, Certificate, db
from utils.datetime_utils import utc_now
from utils.db_transaction import commit_or_rollback

logger = logging.getLogger(__name__)


def record(cert_id, serial, error) -> None:
    """Keep the failure of *cert_id*; its webhook leaves for the first pass that fails, not for each."""
    now = utc_now()
    row = AutoRenewalFailure.query.filter_by(certificate_id=cert_id).first()
    first = row is None or row.serial_number != serial
    if row is None:
        row = AutoRenewalFailure(certificate_id=cert_id)
        db.session.add(row)
    if first:
        row.serial_number, row.first_failed_at, row.emailed_at = serial, now, None
    row.error, row.last_failed_at = error, now
    if not commit_or_rollback(logger, f"Auto-renewal failure of cert {cert_id} not kept") or not first:
        return
    cert = db.session.get(Certificate, cert_id)
    if cert is not None:
        from services.webhook_service import emit_cert_auto_renewal_failed
        emit_cert_auto_renewal_failed(cert.to_dict(), error, ca_refid=cert.caref)


def prune(failed_ids) -> None:
    """After a pass: only what it failed stays, and what expired unrenewed (no pass takes it any more)."""
    now = utc_now()
    rows = db.session.query(AutoRenewalFailure, Certificate).outerjoin(
        Certificate, Certificate.id == AutoRenewalFailure.certificate_id).all()
    for row, cert in rows:
        open_ = (cert is not None and cert.serial_number == row.serial_number and not cert.revoked
                 and not cert.archived and (cert.id in failed_ids or (cert.valid_to and cert.valid_to <= now)))
        if not open_:
            db.session.delete(row)
    commit_or_rollback(logger, 'Settled auto-renewal failures not removed')


def not_mailed(errors) -> list:
    """The *errors* of a pass whose e-mail never reached anyone."""
    ids = {row.certificate_id for row in AutoRenewalFailure.query.filter(
        AutoRenewalFailure.certificate_id.in_([e['cert_id'] for e in errors]),
        AutoRenewalFailure.emailed_at.is_(None))}
    return [e for e in errors if e['cert_id'] in ids]


def mailed(errors) -> None:
    AutoRenewalFailure.query.filter(
        AutoRenewalFailure.certificate_id.in_([e['cert_id'] for e in errors])).update(
        {'emailed_at': utc_now()}, synchronize_session=False)
    commit_or_rollback(logger, 'Auto-renewal failure e-mail sent but not noted: it will leave again')
