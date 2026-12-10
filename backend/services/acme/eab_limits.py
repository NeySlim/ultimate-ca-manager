"""What an EAB credential allows an ACME account bound to it (#491, #477): validation types,
profiles, and quotas of certificates issued over sliding windows.

Refusals follow RFC 8555: a type or a profile the credential does not allow is ``unauthorized``
(§6.7, the client lacks sufficient authorization), a quota reached is ``rateLimited`` with a
Retry-After (§6.6). An account bound to no credential is never limited here.
"""
import logging
import math
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from sqlalchemy import select, update

from models import db
from models.acme_models import EAB_QUOTA_MAX_WINDOW, AcmeEabCredential, AcmeEabIssuance
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

TYPE_NAMES = {'dv': 'DV', 'ov': 'OV', 'iv': 'IV', 'ev': 'EV', 'none': 'without validation type'}


def _now():
    return utc_now()


@dataclass(frozen=True)
class QuotaRefusal:
    detail: str
    retry_after: int


def template_validation_type(template_id) -> Optional[str]:
    """dv, ov, iv or ev from the one CA/B Forum reserved policy of a template; None otherwise."""
    if not template_id:
        return None
    from models.certificate_template import CertificateTemplate
    from services.template_service import template_extensions
    from utils.qc_statements import RESERVED_POLICY_OIDS, template_policy_oids
    template = db.session.get(CertificateTemplate, template_id)
    if template is None:
        return None
    found = {RESERVED_POLICY_OIDS[o] for o in template_policy_oids(template_extensions(template))
             if o in RESERVED_POLICY_OIDS}
    return found.pop() if len(found) == 1 else None


def order_validation_type(profile_name, ca=None) -> str:
    """The validation type of certificates issued under *profile_name*: the template's, else the
    one a CA in the CA/Browser Forum mode adds (BR 7.1.2.7.9), else the CA's own CPS policy
    when it is reserved (build_certificate_policies emits it), else 'none'."""
    from services.acme import profiles as acme_profiles
    from utils.qc_statements import RESERVED_POLICY_OIDS
    kind = template_validation_type(acme_profiles.issuance_params(profile_name).get('template_id'))
    if kind is None and ca is not None and getattr(ca, 'cabf_mode', False) is True:
        kind = getattr(ca, 'cabf_validation_type', None) or 'dv'
    if kind is None and ca is not None and getattr(ca, 'cps_enabled', False) and getattr(ca, 'cps_uri', None):
        kind = RESERVED_POLICY_OIDS.get(getattr(ca, 'cps_oid', None))
    return kind or 'none'


def restriction_refusal(cred: AcmeEabCredential, profile_name, kind: str) -> Optional[str]:
    """Why *cred* refuses an order of *profile_name* and validation type *kind*; None if it allows it."""
    profiles = cred.allowed_profiles
    if profiles is not None and (profile_name or '') not in profiles:
        shown = f"'{profile_name}'" if profile_name else 'without a profile'
        return f"Certificate profile {shown} is not allowed by this account's external account binding"
    kinds = cred.allowed_validation_types
    if kinds is not None and kind not in kinds:
        return (f"Certificates {'of validation type ' if kind != 'none' else ''}{TYPE_NAMES[kind]} "
                "are not allowed by this account's external account binding")
    return None


def _window_text(seconds: int) -> str:
    for unit, size in (('year', 365 * 86400), ('day', 86400), ('hour', 3600), ('minute', 60)):
        if seconds % size == 0:
            n = seconds // size
            return f"{n} {unit}{'s' if n != 1 else ''}"
    return f"{seconds} second{'s' if seconds != 1 else ''}"


def _rules_for(cred: AcmeEabCredential, kind: Optional[str]):
    """The quota rules of *cred* that count *kind* (every rule when *kind* is None)."""
    return [r for r in (cred.quotas or ()) if kind is None or r['validation_type'] in (None, kind)]


def _issued(kid, since):
    """(issued_at, validation_type) of the issuances under *kid* after *since*, oldest first."""
    return db.session.execute(
        select(AcmeEabIssuance.issued_at, AcmeEabIssuance.validation_type)
        .where(AcmeEabIssuance.eab_kid == kid, AcmeEabIssuance.issued_at > since)
        .order_by(AcmeEabIssuance.issued_at)).all()


def _matching(rows, rule, start):
    return [at for at, kind in rows if at > start and rule['validation_type'] in (None, kind)]


def quota_refusal(cred: AcmeEabCredential, kind: str, now=None) -> Optional[QuotaRefusal]:
    """The refusal of one more certificate of *kind* under *cred*, or None when every rule allows it.

    Retry-After is the wait until the most constraining rule is met again: the moment the
    oldest issuance that keeps it full leaves its window."""
    rules = _rules_for(cred, kind)
    if not rules:
        return None
    now = now or _now()
    rows = _issued(cred.kid, now - timedelta(seconds=max(r['window_seconds'] for r in rules)))
    waits, broken = [], []
    for rule in rules:
        window = rule['window_seconds']
        times = _matching(rows, rule, now - timedelta(seconds=window))
        if len(times) < rule['count']:
            continue
        if rule['count'] == 0:
            waits.append(window)
        else:
            leaves = times[len(times) - rule['count']] + timedelta(seconds=window)
            waits.append(max(1, math.ceil((leaves - now).total_seconds())))
        noun = 'certificate' if rule['count'] == 1 else 'certificates'
        kind = rule['validation_type']
        scope = (f'{noun} {TYPE_NAMES[kind]}' if kind == 'none'      # 'without validation type' follows
                 else f'{TYPE_NAMES[kind]} {noun}' if kind else noun)
        broken.append(f"{rule['count']} {scope} every {_window_text(window)}")
    if not broken:
        return None
    return QuotaRefusal(
        detail=f"Issuance limit of this account's external account binding reached: {'; '.join(broken)}",
        retry_after=max(waits))


def usage(cred: AcmeEabCredential, now=None):
    """Each quota rule of *cred* with ``used``, the certificates it counts in its window now."""
    rules = cred.quotas or []
    if not rules:
        return []
    now = now or _now()
    rows = _issued(cred.kid, now - timedelta(seconds=max(r['window_seconds'] for r in rules)))
    return [{**r, 'used': len(_matching(rows, r, now - timedelta(seconds=r['window_seconds'])))}
            for r in rules]


def _lock(cred_id) -> Optional[AcmeEabCredential]:
    """The credential row, locked until the transaction ends: SELECT ... FOR UPDATE on PostgreSQL;
    on SQLite a write, which takes the database's write lock."""
    if db.engine.dialect.name == 'postgresql':
        db.session.execute(select(AcmeEabCredential.id).where(AcmeEabCredential.id == cred_id).with_for_update())
    else:
        db.session.execute(update(AcmeEabCredential).where(AcmeEabCredential.id == cred_id)
                           .values(status=AcmeEabCredential.status))
    return db.session.execute(select(AcmeEabCredential).where(AcmeEabCredential.id == cred_id)
                              .execution_options(populate_existing=True)).scalar_one_or_none()


def reserve(cred_id: int, order_id: str, kind: str, commit: bool = True):
    """Count one issuance of *kind* under the credential, if its quotas allow it.

    Returns (issuance id, None) or (None, QuotaRefusal). The check and the row are one transaction
    under the credential's row lock, committed before signing: concurrent finalizes, on any node,
    see each other's rows, and the lock is not held while the CA signs. With ``commit=False`` (an
    approval's transaction) the row is only flushed: the caller's commit or rollback decides it,
    together with the approver's vote, and the row lock stays held through the signing (HSM, CT)
    until the approval route commits, holding back the other writes of that credential row (on
    SQLite, of the whole database).
    A refusal leaves the transaction to the caller."""
    try:
        cred = _lock(cred_id)
        if cred is None:
            return None, None
        now = _now()
        refusal = quota_refusal(cred, kind, now)
        if refusal is not None:
            return None, refusal
        db.session.query(AcmeEabIssuance).filter(
            AcmeEabIssuance.eab_kid == cred.kid,
            AcmeEabIssuance.issued_at <= now - timedelta(seconds=EAB_QUOTA_MAX_WINDOW),
        ).delete(synchronize_session=False)
        row = AcmeEabIssuance(eab_kid=cred.kid, order_id=order_id, validation_type=kind, issued_at=now)
        db.session.add(row)
        if commit:
            db.session.commit()
        else:
            db.session.flush()
        return row.id, None
    except Exception:
        db.session.rollback()
        raise


def release(issuance_id, commit: bool = True) -> None:
    """Forget a reservation whose certificate was not issued; ``commit=False`` inside an approval's
    transaction, whose rollback must still drop the vote."""
    if not issuance_id:
        return
    try:
        db.session.query(AcmeEabIssuance).filter(AcmeEabIssuance.id == issuance_id).delete(
            synchronize_session=False)
        if commit:
            db.session.commit()
        else:
            db.session.flush()
    except Exception:  # noqa: BLE001 - a row left behind only counts against the quota, never for it
        db.session.rollback()
        logger.exception("EAB quota: reservation %s not released", issuance_id)


def forget(kid: str) -> None:
    """Drop the issuances of a credential being deleted (same transaction as the delete)."""
    db.session.query(AcmeEabIssuance).filter(AcmeEabIssuance.eab_kid == kid).delete(synchronize_session=False)
