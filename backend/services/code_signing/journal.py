"""The journal of code signatures: one line per signature, opened before the key is used and completed
before the signature is handed out. The hourly quota of a profile counts these lines."""
import logging
import math
import time
import uuid
from datetime import timedelta

from sqlalchemy import select, update

from models import db
from models.code_signing import PENDING, SIGNED, CodeSignature, CodeSigningProfile
from services.scheduler_leader import cluster_utc_now

logger = logging.getLogger(__name__)

WINDOW = timedelta(hours=1)
# One audit entry per key and reason over this many seconds, in each process
REFUSAL_INTERVAL = 300
_MAX_REFUSALS = 1024
_refused = {}
_clock = time.monotonic


class JournalUnavailable(Exception):
    """The line could not be written: no signature is made, or the one made is not handed out."""


class QuotaReached(Exception):
    def __init__(self, quota, retry_after):
        super().__init__(f'The profile signs at most {quota} files an hour')
        self.retry_after = retry_after


class ProfileChanged(Exception):
    """The profile was disabled, deleted or given another certificate since it was read."""


def _lock(profile_id):
    """The profile, its row locked until the transaction ends: FOR UPDATE on PostgreSQL, a write on
    SQLite, which takes the database's write lock."""
    if db.engine.dialect.name == 'postgresql':
        db.session.execute(select(CodeSigningProfile.id).where(CodeSigningProfile.id == profile_id).with_for_update())
    else:
        db.session.execute(update(CodeSigningProfile).where(CodeSigningProfile.id == profile_id)
                           .values(enabled=CodeSigningProfile.enabled, updated_at=CodeSigningProfile.updated_at)
                           .execution_options(synchronize_session=False))
    return db.session.execute(select(CodeSigningProfile).where(CodeSigningProfile.id == profile_id)
                              .execution_options(populate_existing=True)).scalar_one_or_none()


def _signed_since(profile_id, since):
    """When each line of the profile after *since* was opened, oldest first; the unfinished ones count."""
    return list(db.session.execute(
        select(CodeSignature.requested_at)
        .where(CodeSignature.profile_id == profile_id, CodeSignature.requested_at > since)
        .order_by(CodeSignature.requested_at)).scalars())


def quota_used(profile_id) -> int:
    """The places taken over the last hour, unfinished lines included."""
    return len(_signed_since(profile_id, cluster_utc_now() - WINDOW))


def reserve(profile_id, *, certificate_refid=None, **line) -> int:
    """Open the line of one signature if the quota allows it; returns its id.

    Counting and writing are one transaction under the profile's row lock, committed here: two
    requests, on any node, see each other's lines, and nothing is locked while UCM signs."""
    try:
        profile = _lock(profile_id)
        if profile is None or not profile.enabled or certificate_refid not in (None, profile.certificate_refid):
            raise ProfileChanged()
        now = cluster_utc_now()
        opened = _signed_since(profile.id, now - WINDOW)
        if len(opened) >= profile.hourly_quota:
            # The line that leaves the window first among those that keep the quota full
            frees = opened[len(opened) - profile.hourly_quota] + WINDOW
            raise QuotaReached(profile.hourly_quota, max(1, math.ceil((frees - now).total_seconds())))
        row = CodeSignature(refid=str(uuid.uuid4()), state=PENDING, requested_at=now, profile_id=profile.id,
                            profile_name=profile.name, certificate_refid=profile.certificate_refid, **line)
        db.session.add(row)
        db.session.flush()
        signature_id = row.id
        db.session.commit()
        return signature_id
    except (QuotaReached, ProfileChanged):
        db.session.rollback()
        raise
    except Exception as exc:
        db.session.rollback()
        logger.error('Code signature refused, its journal line was not written: %s', type(exc).__name__)
        raise JournalUnavailable() from exc


def complete(signature_id, **signed) -> CodeSignature:
    """Close the line with what was signed. JournalUnavailable: the caller hands nothing out."""
    try:
        closed = db.session.execute(
            update(CodeSignature).where(CodeSignature.id == signature_id, CodeSignature.state == PENDING)
            .values(state=SIGNED, completed_at=cluster_utc_now(), **signed)
            .execution_options(synchronize_session=False)).rowcount
        if closed != 1:
            raise RuntimeError('the line is no longer open')
        db.session.commit()
        return db.session.execute(select(CodeSignature).where(CodeSignature.id == signature_id)
                                  .execution_options(populate_existing=True)).scalar_one()
    except Exception as exc:
        db.session.rollback()
        logger.error('Code signature %s discarded, its journal line was not completed: %s',
                     signature_id, type(exc).__name__)
        raise JournalUnavailable() from exc


def release(signature_id) -> None:
    """Remove the open line of a signature the engine refused or discarded: nothing was handed out."""
    try:
        CodeSignature.query.filter_by(id=signature_id, state=PENDING).delete(synchronize_session=False)
        db.session.commit()
    except Exception:  # noqa: BLE001 - a line left open counts against the quota, never for it
        db.session.rollback()
        logger.exception('Code signature %s: open line not removed', signature_id)


def forget_refusals():
    _refused.clear()


def audit_refusal(mark, caller, reason, message, profile_name=None) -> None:
    """Audit a refusal, once per *mark* and reason every REFUSAL_INTERVAL: a stolen key that insists, renamed
    or not, does not fill the audit trail. The next entry says how many were left out."""
    from services.audit_service import AuditService
    now, mark = _clock(), (mark, reason)
    since, left_out = _refused.get(mark, (None, 0))
    if since is not None and now - since < REFUSAL_INTERVAL:
        _refused[mark] = (since, left_out + 1)
        return
    if len(_refused) >= _MAX_REFUSALS:
        _refused.clear()
    _refused[mark] = (now, 0)
    more = f'; {left_out} more since the previous entry' if left_out else ''
    AuditService.log_action(
        action='code_signing_refused', resource_type='code_signing_profile', resource_name=profile_name,
        details=f'Code signature refused to {caller} ({reason}): {message}{more}', success=False)


def reach(certificate_ids):
    """What the revocation of these certificates reaches: {count, pending, first_at, last_at}, or None.
    ``count`` is what was signed, ``pending`` what may have been: lines opened and never completed.

    Counted by the digest of the certificate: a renewal in place keeps the refid of the earlier one."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    import base64
    from models import Certificate
    digests = set()
    for (crt,) in db.session.query(Certificate.crt).filter(Certificate.id.in_(list(certificate_ids))):
        try:
            digests.add(x509.load_pem_x509_certificate(base64.b64decode(crt)).fingerprint(hashes.SHA256()).hex())
        except Exception:  # noqa: BLE001 - what does not read signed nothing here
            continue
    if not digests:
        return None
    from utils.datetime_utils import utc_isoformat
    opened, first, last = db.session.query(
        db.func.count(CodeSignature.id), db.func.min(CodeSignature.requested_at),
        db.func.max(CodeSignature.requested_at)).filter(CodeSignature.certificate_sha256.in_(digests)).one()
    if not opened:
        return None
    pending = CodeSignature.query.filter(CodeSignature.certificate_sha256.in_(digests),
                                         CodeSignature.state == PENDING).count()
    return {'count': opened - pending, 'pending': pending, 'first_at': utc_isoformat(first),
            'last_at': utc_isoformat(last)}


def reach_sentence(reached) -> str:
    """``reach`` in words, to follow the message of the revocation."""
    if not reached:
        return ''
    signed, maybe = reached['count'], reached['pending']
    since = f"since {reached['first_at'][:10]}: see the code signing journal"
    if not signed:
        return f". {maybe} file{'s' if maybe > 1 else ''} may have been signed with it {since}"
    files = '1 file was' if signed == 1 else f'{signed} files were'
    more = f', and {maybe} more may have been,' if maybe else ''
    return f'. {files} signed with it{more} {since}'
