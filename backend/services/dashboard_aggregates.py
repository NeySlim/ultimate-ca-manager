"""Overview aggregates: work queue, protocol health, compliance, issuance.

Each figure is a COUNT or GROUP BY run by the database, bounded in rows and in
statements whatever the table sizes. Nothing here loads ``crt`` or ``prv``:
key size and signature hash are the ``key_bits`` / ``sig_hash`` columns, set
whenever a certificate is stored (``models/certificate.py``).
"""
import logging
import re
from datetime import datetime, timedelta
from functools import lru_cache

from sqlalchemy.orm import aliased, joinedload
from sqlalchemy import (DateTime, String, and_, bindparam, case, cast, false, func, literal, literal_column,
                        null, or_, select, text, true, type_coerce, union_all)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import FunctionElement

from models import (AutoRenewalFailure, CA, Certificate, DeployBinding, DeployDelivery, DeployTarget, SystemConfig,
                    db)
from models.acme_models import AcmeClientOrder, AcmeOrder
from models.ca import cached_scope
from models.audit_log import AuditLog
from models.certificate_template import CertificateTemplate
from models.crl import CRLMetadata
from models.hsm import CREDENTIALS_REFUSED, HsmProvider
from models.key_recovery import KeyRecoveryRequest, STATUS_PENDING
from models.policy import ApprovalRequest
from models.scep import SCEPRequest
from models.truststore import TrustedCertificate
from services.dashboard_failures import failed_renewal_ids, first_order_conditions, name_causes, open_deployments
from services.ocsp_responder_renewal import renewed_by_responder_task
from utils.cert_status import EXPIRY_WINDOW_DAYS, current_condition, holds_certificate, orphan_condition
from utils.datetime_utils import to_naive_utc, utc_isoformat, utc_now
from utils.days_remaining import days_remaining
from utils.db_url import JIT_OFF_IN_TRANSACTION
from utils.sqlite_hints import indexed_by

logger = logging.getLogger(__name__)

QUEUE_KINDS = ('acme_order_failed', 'acme_client_renewal_failed', 'approval_pending',
               'scep_request_pending', 'key_recovery_pending', 'revocation_unpublished',
               'crl_due', 'crl_missing', 'crl_refused',
               'manual_renewal_due', 'client_renewal_overdue', 'auto_renewal_blocked',
               'renewal_declined', 'ca_expiring', 'deploy_binding_left_behind',
               'https_binding_left_behind', 'truststore_expiring',
               'hsm_provider_suspended', 'hsm_provider_failing', 'auto_renewal_failed',
               'acme_client_order_failed', 'deploy_failed', 'crl_deploy_failed', 'alert_email_failing')
ACME_FAILURE_LOOKBACK_DAYS = 7
# A dedicated TSA signer this close to expiry is an alert (the renewal window of the signer)
TSA_SIGNER_WARN_DAYS = 30
CRITICAL_WITHIN = timedelta(hours=24)
DEFAULT_CRL_VALIDITY_DAYS = 7
CA_EXPIRY_WARNING_DAYS = 365
CA_EXPIRY_CRITICAL_DAYS = 90
# Trust anchors: the 2.x home page listed those expiring within 90 days and the expired ones
TRUSTSTORE_EXPIRY_DAYS = 90
# What a caller must hold to see a kind or a witness; absent here means ``read:dashboard`` is enough
KIND_PERMISSION = {'truststore_expiring': 'read:truststore', 'alert_email_failing': 'read:settings',
                   'hsm_provider_suspended': 'read:hsm', 'hsm_provider_failing': 'read:hsm'}
# The permission each kind's rows belong to (#464): without it a kind is neither listed nor
# counted, and held on some CAs only it lists the rows of those CAs (scope_of answers)
KIND_SCOPE = {
    'acme_order_failed': 'read:acme', 'acme_client_renewal_failed': 'read:acme',
    'approval_pending': 'read:approvals', 'scep_request_pending': 'read:scep',
    'key_recovery_pending': 'read:key_recovery',
    'revocation_unpublished': 'read:cas', 'crl_due': 'read:cas', 'crl_missing': 'read:cas',
    'crl_refused': 'read:cas', 'ca_expiring': 'read:cas',
    'manual_renewal_due': 'read:certificates', 'client_renewal_overdue': 'read:certificates',
    'auto_renewal_blocked': 'read:certificates', 'renewal_declined': 'read:certificates',
    'deploy_binding_left_behind': 'read:certificates', 'https_binding_left_behind': 'read:certificates',
    'truststore_expiring': 'read:truststore',
    'hsm_provider_suspended': 'read:hsm', 'hsm_provider_failing': 'read:hsm',
    'auto_renewal_failed': 'read:certificates', 'acme_client_order_failed': 'read:acme',
    'deploy_failed': 'read:certificates', 'crl_deploy_failed': 'read:cas', 'alert_email_failing': 'read:settings',
}
WITNESS_PERMISSION = {'smtp': 'read:settings', 'webhooks': 'read:settings', 'auto_renewal': 'read:settings',
                      'strict_readers': 'read:settings'}
# Rows of the strict readers witness the API lists; its count covers them all
STRICT_READERS_MAX_ITEMS = 50
# A protocol series counts over every CA: for who reads that protocol everywhere (#464)
PROTOCOL_PERMISSION = {'acme': 'read:acme', 'scep': 'read:scep', 'est': 'read:est'}
# Python's compliance grade calls a lifetime long from 399 whole days on
SERVER_LIFETIME_MAX_DAYS = 398
RSA_MIN_BITS = 3072
WEAK_SIG_HASHES = ('sha1', 'md5')
# Enrolment protocols whose client holds the key and renews on its own (not msca: UCM submits those to AD CS)
CLIENT_RENEWED_SOURCES = ('acme', 'letsencrypt', 'scep', 'est', 'wstep')
# Such a client still not renewed this close to expiry is overdue
CLIENT_RENEWAL_OVERDUE_DAYS = 7

_HREF = {
    'acme_order_failed': '/acme?tab=localorders&order={id}',
    'acme_client_renewal_failed': '/acme?tab=letsencryptorders&order={id}',
    'approval_pending': '/approvals?request={id}',
    'scep_request_pending': '/scep-config?tab=requests&request={id}',
    'key_recovery_pending': '/key-recovery?request={id}',
    'revocation_unpublished': '/crl-ocsp?ca={id}',
    'crl_due': '/crl-ocsp?ca={id}',
    'crl_missing': '/crl-ocsp?ca={id}',
    'crl_refused': '/crl-ocsp?ca={id}',
    'manual_renewal_due': '/certificates/{id}',
    'client_renewal_overdue': '/certificates/{id}',
    'auto_renewal_blocked': '/certificates/{id}',
    'renewal_declined': '/certificates/{id}',
    'ca_expiring': '/cas/{id}',
    'deploy_binding_left_behind': '/certificates/{certificate_id}?binding={id}',
    'https_binding_left_behind': '/settings?tab=https',
    'truststore_expiring': '/truststore/{id}',
    'hsm_provider_suspended': '/hsm?item={id}',
    'hsm_provider_failing': '/hsm?item={id}',
    'auto_renewal_failed': '/certificates/{id}',
    'acme_client_order_failed': '/acme?tab=letsencryptorders&order={id}',
    'deploy_failed': '/certificates/{id}',
    'crl_deploy_failed': '/crl-ocsp?ca={id}',
    'alert_email_failing': '/settings?tab=email',
}


_CRITICAL, _WARNING = literal_column('0'), literal_column('1')


@lru_cache(maxsize=None)
def _alias(model, role):
    """The alias of *model* in one *role*, made once per process like the conditions without a parameter:
    SQLAlchemy copies every column of a new alias, which took half the time of a call."""
    return aliased(model, name=role)


def _const(kind):
    """A kind name inlined as SQL text (from QUEUE_KINDS only): PostgreSQL types it as text."""
    if kind not in QUEUE_KINDS:
        raise ValueError(kind)
    return literal_column(f"'{kind}'", String)


def _not_archived(model=Certificate):
    return or_(model.archived.is_(False), model.archived.is_(None))


def _crl_rows(kinds):
    """(CA records publishing a CRL that share their subject, CAs in the mode): the rows the CRL kinds
    judge in Python, taken from the CA list the queue reads once per request."""
    from collections import Counter
    from services.cert.chain_revocation import every_ca_of_request
    pairs_asked, mode_asked = bool({'crl_due', 'crl_missing'} & set(kinds)), 'crl_refused' in kinds
    if not (pairs_asked or mode_asked):
        return [], []
    every = every_ca_of_request()
    subjects = Counter(ca.subject for ca in every if ca.subject is not None)
    return ([ca for ca in every if pairs_asked and ca.cdp_enabled is True and subjects[ca.subject] > 1],
            [ca for ca in every if mode_asked and ca.cabf_mode is True])


def _same_key_pairs(publishing):
    """(refid, other refid) of the CA records *publishing* that share their subject and key with
    another record, matched within the CA list already read: no statement per record."""
    from services.cert.chain_revocation import every_ca_of_request
    from utils.cert_issuer import same_key_refids
    every = every_ca_of_request() if publishing else []
    return [(ca.refid, other) for ca in publishing for other in same_key_refids(ca, every) if other != ca.refid]


def _active_ca(now):
    """A CA that holds its certificate, is not revoked and has not expired."""
    return and_(CA.crt.isnot(None), CA.crt != '', or_(CA.revoked.is_(False), CA.revoked.is_(None)),
                or_(CA.valid_to.is_(None), CA.valid_to > now))


def _day(value) -> str:
    """DATE() comes back as a string on SQLite and as a date on PostgreSQL."""
    return value.isoformat() if hasattr(value, 'isoformat') else str(value)


class utc_day(FunctionElement):
    """The UTC day of a stored naive-UTC instant, its last microsecond included."""
    name = 'utc_day'
    inherit_cache = True


@compiles(utc_day)
def _utc_day_sqlite(element, compiler, **kw):
    # date() rounds to the millisecond, so on days 29 to 31 the last half millisecond moved to the next day
    return 'date(substr(%s, 1, 19))' % compiler.process(element.clauses, **kw)


@compiles(utc_day, 'postgresql')
def _utc_day_pg(element, compiler, **kw):
    return 'date(%s)' % compiler.process(element.clauses, **kw)


def _window(days, now):
    start = datetime.combine(now.date() - timedelta(days=days - 1), datetime.min.time())
    return start, [(start.date() + timedelta(days=i)).isoformat() for i in range(days)]


def _renewal_config():
    from services.auto_renewal_service import AutoRenewalService
    return AutoRenewalService.get_renewal_config()


DECLINED_PAGE = 500
# Superset of what LIKE '%"certificate_id": <id>,%' matches: '_' is any character, ASCII case folds on SQLite
_NAMED_ID = re.compile(r'"certificate.id": ([0-9]+),', re.IGNORECASE | re.DOTALL)


def _declined_ids(now, days):
    """The certificates a renewal kind can list (live, due within *days*) that a rejected renewal
    request may name: only those run the correlated LIKE. Requests are read by pages of
    DECLINED_PAGE, from the oldest such certificate's issuance (an older one declines none; no
    date limit when one of them has no valid_from)."""
    live = _live_until(now, days)
    total, dated, oldest = db.session.execute(select(
        func.count(), func.count(Certificate.valid_from), func.min(Certificate.valid_from)).where(*live)).one()
    query = select(ApprovalRequest.id, ApprovalRequest.request_data).where(
        ApprovalRequest.request_type == 'renewal', ApprovalRequest.status == 'rejected',
        ApprovalRequest.request_data.isnot(None))
    # One page statement even when none is due
    if not total:
        query = query.where(false())
    elif dated == total:
        query = query.where(ApprovalRequest.created_at >= oldest)
    found, after = set(), None
    while True:
        page = db.session.execute((query if after is None else query.where(ApprovalRequest.id > after))
                                  .order_by(ApprovalRequest.id).limit(DECLINED_PAGE)).all()
        if not page:
            return sorted(found)
        after = page[-1][0]
        named = sorted({int(m) for _, data in page for m in _NAMED_ID.findall(data)} - found)
        if named:
            found.update(db.session.execute(select(Certificate.id).where(
                Certificate.id.in_(bindparam(None, named, expanding=True, literal_execute=True)), *live)).scalars())
        # a short page is the last one
        if len(page) < DECLINED_PAGE:
            return sorted(found)


def renewal_inputs(now=None):
    """What the renewal kinds read outside their statement: the auto-renewal settings, the declined
    ids and the failed ones."""
    config = _renewal_config()
    days = max(EXPIRY_WINDOW_DAYS, CLIENT_RENEWAL_OVERDUE_DAYS, config['days_before_expiry'])
    return {**config, 'declined_ids': _declined_ids(now or utc_now(), days),
            'failed_ids': failed_renewal_ids(db.session) if config['enabled'] else []}


# ------------------------------------------------------------------ queue

def _can_publish():
    """The CRL needs the CA's key, and an offline CA publishes nothing until it is back."""
    return or_(and_(CA.prv.isnot(None), CA.prv != ''), CA.hsm_key_id.isnot(None)), CA.offline.isnot(True)


def _within_half_validity(next_update, now, dialect):
    """``next_update`` comes before now + half the CA's CRL validity (7 days when unset or 0, as the CA reports it)."""
    days = func.coalesce(func.nullif(CA.crl_validity_days, 0), DEFAULT_CRL_VALIDITY_DAYS)
    if dialect == 'sqlite':
        return (func.julianday(next_update) - func.julianday(literal(now, DateTime))) * 2 < days
    return next_update < literal(now, DateTime) + func.make_interval(0, 0, 0, 0, days * 12)


@lru_cache(maxsize=None)
def latest_full_crl():
    """``(ca_id, next_update)`` of the newest full CRL by number, uploads included, as the CDP serves it."""
    full_crl = or_(CRLMetadata.is_delta.is_(False), CRLMetadata.is_delta.is_(None))
    newest = (select(CRLMetadata.ca_id.label('ca_id'), func.max(CRLMetadata.crl_number).label('number'))
              .where(full_crl).group_by(CRLMetadata.ca_id).subquery())
    return (select(CRLMetadata.ca_id.label('ca_id'), CRLMetadata.next_update.label('next_update'),
                   CRLMetadata.this_update.label('this_update'))
            .join(newest, and_(newest.c.ca_id == CRLMetadata.ca_id, newest.c.number == CRLMetadata.crl_number))
            .subquery())


def _scope_conditions(kind, ca_ids, held):
    """The rows of *kind* about the CAs *ca_ids* (#464); *held* is the aliased certificate of the
    binding kinds."""
    from auth.ca_scope import scope_condition
    if kind == 'approval_pending':
        return [ApprovalRequest.ca_id.in_(sorted(ca_ids))]
    if kind == 'key_recovery_pending':
        return [KeyRecoveryRequest.cert_refid.in_(select(Certificate.refid).where(
            scope_condition(frozenset(ca_ids))))]
    if kind in ('revocation_unpublished', 'crl_due', 'crl_missing', 'crl_refused', 'ca_expiring',
                'crl_deploy_failed'):
        return [CA.id.in_(sorted(ca_ids))]
    if kind in ('hsm_provider_suspended', 'hsm_provider_failing'):
        return [false()]  # a provider belongs to no CA
    if kind in ('deploy_binding_left_behind', 'https_binding_left_behind'):
        return [scope_condition(frozenset(ca_ids), held.caref)]
    return [scope_condition(frozenset(ca_ids))]


def _holds_a_suspension(in_mode):
    """The CA's CRL lists an entry on hold, as the gate reads it, among the CAs *in_mode*."""
    from services.cabf.revocation import cas_refusing_their_crl
    return CA.id.in_(cas_refusing_their_crl(in_mode))


def _queue_union(now, dialect, kinds=QUEUE_KINDS, scoped=None, unpublished=None, alerts=None):
    """One SELECT per kind, all shaped (kind, rank, id, label, due_at); rank 0 is critical.
    Only the *kinds* given; *scoped* maps a kind to the CA ids its rows are kept to; *unpublished*
    (``cas_to_publish``) names the CAs whose served CRL misses a final revocation; *alerts* is
    what notification.reach.alert_problem answered."""
    unpublished = unpublished or {}
    soon = now + CRITICAL_WITHIN
    config = renewal_inputs(now)  # read once: four kinds depend on it
    # type_coerce, not CAST: SQLite would turn CAST(... AS DATETIME) into a number
    text_label = lambda col: type_coerce(col, String)  # noqa: E731
    due = lambda col: type_coerce(col, DateTime)  # noqa: E731
    scoped = scoped or {}
    held = _alias(Certificate, 'held')
    parts = []
    publishing, in_mode = _crl_rows(kinds)

    def add(kind, statement):
        if kind in kinds:
            if kind in scoped:
                statement = statement.where(*_scope_conditions(kind, scoped[kind], held))
            parts.append(statement)

    add('acme_order_failed', select(
        _const('acme_order_failed').label('kind'), _CRITICAL.label('rank'),
        AcmeOrder.id.label('id'), text_label(AcmeOrder.identifiers).label('label'),
        due(AcmeOrder.created_at).label('due_at'),
    ).where(AcmeOrder.status == 'invalid',
            AcmeOrder.created_at >= now - timedelta(days=ACME_FAILURE_LOOKBACK_DAYS)))

    add('acme_client_renewal_failed', select(
        _const('acme_client_renewal_failed').label('kind'), _CRITICAL.label('rank'),
        AcmeClientOrder.id.label('id'), text_label(AcmeClientOrder.domains).label('label'),
        due(func.coalesce(AcmeClientOrder.last_error_at, AcmeClientOrder.created_at)).label('due_at'),
    ).where(AcmeClientOrder.renewal_failures > 0))

    approval_due = func.coalesce(ApprovalRequest.expires_at, ApprovalRequest.created_at)
    add('approval_pending', select(
        _const('approval_pending').label('kind'),
        case((and_(ApprovalRequest.expires_at.isnot(None), ApprovalRequest.expires_at < soon), _CRITICAL),
             else_=_WARNING).label('rank'),
        ApprovalRequest.id.label('id'), text_label(ApprovalRequest.request_type).label('label'),
        due(approval_due).label('due_at'),
    ).where(ApprovalRequest.status == 'pending'))

    add('scep_request_pending', select(
        _const('scep_request_pending').label('kind'), _WARNING.label('rank'),
        SCEPRequest.id.label('id'), text_label(SCEPRequest.subject).label('label'),
        due(SCEPRequest.created_at).label('due_at'),
    ).where(SCEPRequest.status == 'pending'))

    add('key_recovery_pending', select(
        _const('key_recovery_pending').label('kind'), _WARNING.label('rank'),
        KeyRecoveryRequest.id.label('id'), text_label(KeyRecoveryRequest.cert_cn).label('label'),
        due(KeyRecoveryRequest.requested_at).label('due_at'),
    ).where(KeyRecoveryRequest.status == STATUS_PENDING))

    latest = latest_full_crl()
    from services.cabf.revocation import MAX_PUBLISH_HOURS
    from models.revoked_serial import RevokedSerial
    from utils.revocation_reasons import HOLD_REASONS

    if unpublished:
        # Read from the serials the CRL lists: a newer CRL that still misses one clears nothing
        add('revocation_unpublished', select(
            _const('revocation_unpublished').label('kind'), _CRITICAL.label('rank'), CA.id.label('id'),
            text_label(CA.descr).label('label'),
            due(case({ca_id: literal(oldest or now, DateTime) for ca_id, (_, oldest) in unpublished.items()},
                     value=CA.id)).label('due_at'),
        ).where(CA.id.in_(sorted(unpublished))))

    def revoked_after_crl(caref):
        # A lookup on the caref index for each CA, never a scan of the records
        return select(RevokedSerial.id).where(RevokedSerial.caref == caref, RevokedSerial.valid_to > now,
                                              RevokedSerial.revoke_reason.in_(HOLD_REASONS),
                                              RevokedSerial.revoked_at > latest.c.this_update).exists()
    # The holds of the CA's key, as the scheduler reads them (CRLSchedulerTask._hold_unlisted)
    missed = [revoked_after_crl(CA.refid)] + [and_(CA.refid == refid, revoked_after_crl(literal(other)))
                                              for refid, other in _same_key_pairs(publishing)]
    stale = or_(latest.c.next_update.is_(None), latest.c.next_update < now,
                # BR 4.9.7: a CA in CA/Browser Forum mode past its cadence, an offline one too (the scheduler skips it)
                and_(CA.cabf_mode.is_(True), latest.c.this_update < now - timedelta(hours=MAX_PUBLISH_HOURS)),
                # A hold recorded after the CRL served: its regeneration failed, the scheduler catches up
                *missed)
    # Critical once stale or missing, unless no key is held to sign it (no pass can); a warning
    # within min(24 h, half the CA's CRL validity)
    holds_key = or_(and_(CA.prv.isnot(None), CA.prv != ''), CA.hsm_key_id.isnot(None), CA.offline.is_(True))
    add('crl_due' if 'crl_due' in kinds else 'crl_missing', select(
        case((latest.c.next_update.is_(None), _const('crl_missing')),
             else_=_const('crl_due')).label('kind'),
        case((and_(stale, holds_key), _CRITICAL), else_=_WARNING).label('rank'),
        CA.id.label('id'), text_label(CA.descr).label('label'),
        due(func.coalesce(latest.c.next_update, literal(now, DateTime))).label('due_at'),
    ).select_from(CA).outerjoin(latest, latest.c.ca_id == CA.id)
     .where(_active_ca(now), CA.cdp_enabled.is_(True), CA.id.notin_(sorted(unpublished)),
            or_(stale, and_(latest.c.next_update < soon,
                            _within_half_validity(latest.c.next_update, now, dialect)))))

    # A CA in CA/Browser Forum mode whose CRL the gate refuses: an entry still on hold (BR 4.9.13)
    if 'crl_refused' in kinds:
        add('crl_refused', select(
            _const('crl_refused').label('kind'), _CRITICAL.label('rank'),
            CA.id.label('id'), text_label(CA.descr).label('label'), due(literal(now, DateTime)).label('due_at'),
        ).where(_active_ca(now), CA.cabf_mode.is_(True), _holds_a_suspension(in_mode)))

    add('manual_renewal_due', select(
        _const('manual_renewal_due').label('kind'),
        case((Certificate.valid_to < soon, _CRITICAL), else_=_WARNING).label('rank'),
        Certificate.id.label('id'), text_label(func.coalesce(func.nullif(Certificate.subject_cn, ''), Certificate.descr)).label('label'),
        due(Certificate.valid_to).label('due_at'),
    ).where(*renewal_conditions('manual_renewal_due', now, config, dialect)))

    cert_label = text_label(func.coalesce(func.nullif(Certificate.subject_cn, ''), Certificate.descr))
    for kind, rank in (('client_renewal_overdue', _WARNING), ('auto_renewal_blocked', _CRITICAL),
                       ('renewal_declined', _WARNING), ('auto_renewal_failed', _CRITICAL)):
        conditions = renewal_conditions(kind, now, config, dialect)
        add(kind, select(
            _const(kind).label('kind'), rank.label('rank'), Certificate.id.label('id'),
            cert_label.label('label'), due(Certificate.valid_to).label('due_at'),
        ).where(*conditions))

    add('ca_expiring', select(
        _const('ca_expiring').label('kind'),
        case((CA.valid_to < now + timedelta(days=CA_EXPIRY_CRITICAL_DAYS), _CRITICAL), else_=_WARNING).label('rank'),
        CA.id.label('id'), text_label(CA.descr).label('label'), due(CA.valid_to).label('due_at'),
    ).where(_active_ca(now), CA.valid_to.isnot(None),
            CA.valid_to < now + timedelta(days=CA_EXPIRY_WARNING_DAYS)))

    # No lower bound, as in 2.x: an anchor expired long ago is still listed, critical
    add('truststore_expiring', select(
        _const('truststore_expiring').label('kind'),
        case((TrustedCertificate.not_after <= now, _CRITICAL), else_=_WARNING).label('rank'),
        TrustedCertificate.id.label('id'), text_label(TrustedCertificate.name).label('label'),
        due(TrustedCertificate.not_after).label('due_at'),
    ).where(TrustedCertificate.not_after.isnot(None),
            TrustedCertificate.not_after <= now + timedelta(days=TRUSTSTORE_EXPIRY_DAYS)))

    suspended = HsmProvider.failure_cause == CREDENTIALS_REFUSED
    for kind, condition in (('hsm_provider_suspended', suspended),
                            ('hsm_provider_failing', and_(HsmProvider.failure_cause.isnot(None), ~suspended))):
        add(kind, select(
            _const(kind).label('kind'), _CRITICAL.label('rank'),
            HsmProvider.id.label('id'), text_label(HsmProvider.name).label('label'),
            due(HsmProvider.failing_since).label('due_at'),
        ).where(condition))

    # Bindings a renewal left on the previous certificate: due when that one expires
    add('deploy_binding_left_behind', select(
        _const('deploy_binding_left_behind').label('kind'), _CRITICAL.label('rank'),
        DeployBinding.id.label('id'), text_label(DeployTarget.name).label('label'),
        due(held.valid_to).label('due_at'),
    ).select_from(DeployBinding)
     .join(DeployTarget, DeployTarget.id == DeployBinding.target_id)
     .join(held, held.id == DeployBinding.certificate_id)
     .where(DeployBinding.attention_reason.isnot(None)))

    from services.binding_attention import HTTPS_LEFT_BEHIND_KEY
    from services.https_binding import BOUND_REFID_KEY
    bound = _alias(SystemConfig, 'bound')
    add('https_binding_left_behind', select(
        _const('https_binding_left_behind').label('kind'), _CRITICAL.label('rank'),
        SystemConfig.id.label('id'), text_label(held.descr).label('label'),
        due(held.valid_to).label('due_at'),
    ).select_from(SystemConfig)
     .join(bound, bound.key == BOUND_REFID_KEY)
     .join(held, held.refid == bound.value, isouter=True)
     .where(SystemConfig.key == HTTPS_LEFT_BEHIND_KEY, SystemConfig.value.isnot(None),
            SystemConfig.value != ''))

    add('acme_client_order_failed', select(
        _const('acme_client_order_failed').label('kind'), _CRITICAL.label('rank'),
        AcmeClientOrder.id.label('id'), text_label(AcmeClientOrder.domains).label('label'),
        due(func.coalesce(AcmeClientOrder.updated_at, AcmeClientOrder.created_at)).label('due_at'),
    ).where(*first_order_conditions(now - timedelta(days=ACME_FAILURE_LOOKBACK_DAYS))))

    # One row per certificate or CA, whatever the number of servers it did not reach
    for kind, owner, name in (('deploy_failed', Certificate, cert_label), ('crl_deploy_failed', CA, text_label(CA.descr))):
        if kind in kinds:
            failed, object_id = open_deployments(kind)
            failed = failed.with_only_columns(object_id.label('owner'), DeployDelivery.failed_at).subquery()
            latest_failure = select(failed.c.owner, func.max(failed.c.failed_at).label('at')).group_by(
                failed.c.owner).subquery()
            live = (_active_ca(now),) if owner is CA else (Certificate.revoked.is_(False), _not_archived())
            add(kind, select(
                _const(kind).label('kind'), _CRITICAL.label('rank'), owner.id.label('id'), name.label('label'),
                due(latest_failure.c.at).label('due_at'),
            ).select_from(owner).join(latest_failure, latest_failure.c.owner == owner.id).where(*live))

    if alerts:
        add('alert_email_failing', select(
            _const('alert_email_failing').label('kind'),
            (_CRITICAL if alerts['critical'] else _WARNING).label('rank'), literal_column('1').label('id'),
            literal(', '.join(alerts['addresses']), String).label('label'),
            literal(alerts['at'] or now, DateTime).label('due_at')))

    return union_all(*parts).cte('queue') if parts else None


@lru_cache(maxsize=None)
def _renewed_by_acme_client():
    """UCM's ACME client renews a certificate only through its issued order with renewal
    on, and only while the global switch, when set, reads 'true' (acme_renewal_service)."""
    switch_off = select(SystemConfig.id).where(
        SystemConfig.key == 'acme.client.renewal_enabled',
        or_(SystemConfig.value.is_(None), func.lower(SystemConfig.value) != 'true')).exists()
    order = indexed_by(select(AcmeClientOrder.id).where(
        AcmeClientOrder.certificate_id == Certificate.id, AcmeClientOrder.renewal_enabled.is_(True),
        AcmeClientOrder.status == 'issued'), AcmeClientOrder, 'ix_acme_client_orders_certificate_id').exists()
    return and_(Certificate.source == 'acme_client', order, ~switch_off)


def _no_key():
    return or_(Certificate.prv.is_(None), Certificate.prv == '')


def _same_names(newer):
    """*newer* is a certificate in force for the same subject and names, from the same CA."""
    return (newer.subject_cn == Certificate.subject_cn, newer.caref == Certificate.caref,
            newer.subject.is_not_distinct_from(Certificate.subject),
            newer.san_dns.is_not_distinct_from(Certificate.san_dns),
            newer.san_ip.is_not_distinct_from(Certificate.san_ip),
            newer.id != Certificate.id, holds_certificate(newer), newer.revoked.is_(False))


def _superseded(now):
    """Same non-empty CN, full subject and SANs from the same CA, by a live
    certificate that itself lies beyond the expiry window."""
    newer = _alias(Certificate, 'newer')
    exists = indexed_by(select(newer.id).where(
        *_same_names(newer), newer.valid_to > now + timedelta(days=EXPIRY_WINDOW_DAYS), _not_archived(newer)),
        newer, 'ix_certificates_caref_subject_cn').exists()
    return or_(and_(Certificate.subject_cn.isnot(None), Certificate.subject_cn != '', exists),
               *replaced_by_name(Certificate))


def _obtained_since(newer, older):
    """*newer*, live, obtained over ACME from a CA not held here, holds the names of *older* and ends later."""
    return and_(newer.source == 'acme_client', newer.caref.is_(None), newer.id != older.id,
                newer.san_dns.is_not_distinct_from(older.san_dns), newer.san_ip.is_not_distinct_from(older.san_ip),
                newer.valid_to > older.valid_to, holds_certificate(newer), newer.revoked.is_(False),
                _not_archived(newer))


@lru_cache(maxsize=None)
def replaced_by_name(older):
    """The conditions, either of which says *older* is replaced, both obtained over ACME (the proxy or UCM's
    client) from a CA not held here: the names tell, whatever CA issued each. An imported certificate is
    left out, its names alone do not say it serves the same place. The latest one is never replaced, so
    one of them always stays in the queue."""
    def _replaced(*link):
        # One join for the statement, not a lookup per certificate
        return select(held.id).join(later, and_(*link, _obtained_since(later, held))).where(
            held.source == 'acme_client', held.caref.is_(None))
    held, later = aliased(Certificate), aliased(Certificate)
    named = indexed_by(_replaced(later.subject_cn == held.subject_cn).where(held.subject_cn != ''),
                       later, 'ix_certificates_caref_subject_cn')
    # A certificate without CN: the ACME profiles that drop it
    unnamed = _replaced(later.san_dns == held.san_dns).where(held.subject_cn.is_(None), later.subject_cn.is_(None))
    return older.id.in_(named), older.id.in_(unnamed)


def _through_proxy():
    """Obtained by an ACME client through the proxy, which keeps its key and renews it."""
    return and_(Certificate.source == 'acme_client', indexed_by(select(AcmeClientOrder.id).where(
        AcmeClientOrder.certificate_id == Certificate.id, AcmeClientOrder.is_proxy_order.is_(True)),
        AcmeClientOrder, 'ix_acme_client_orders_certificate_id').exists())


@lru_cache(maxsize=None)
def _client_renewed():
    """Protocol enrolment without a stored key: the client renews it itself."""
    return and_(_no_key(), or_(
        and_(Certificate.source.isnot(None), Certificate.source.in_(CLIENT_RENEWED_SOURCES)), _through_proxy()))


def client_renews(cert) -> bool:
    """Whether the client that asked for *cert* renews it: it keeps the key, UCM does not hold it."""
    return db.session.query(Certificate.id).filter(Certificate.id == cert.id, _client_renewed()).first() is not None


def replacement_of(cert):
    """The latest certificate that replaces *cert*, obtained over ACME from a CA not held here, by the rule
    of the work queue (``replaced_by_name``); None when none does."""
    if cert.source != 'acme_client' or cert.caref or cert.valid_to is None or not (cert.subject_cn or cert.san_dns):
        return None
    same_cn = Certificate.subject_cn == cert.subject_cn if cert.subject_cn else Certificate.subject_cn.is_(None)
    return Certificate.query.filter(same_cn, _obtained_since(Certificate, cert)).order_by(
        Certificate.valid_to.desc(), Certificate.id.desc()).first()


def _live_until(now, days):
    return [holds_certificate(), Certificate.revoked.is_(False), _not_archived(),
            Certificate.valid_to.isnot(None), Certificate.valid_to > now,
            Certificate.valid_to <= now + timedelta(days=days)]


def _manual_renewal_conditions(now, config):
    """Issued, live, inside the expiry window, left alone by auto-renewal (no stored key, a
    source it skips, or auto-renewal off). Excludes: a declined renewal, a delegated OCSP
    responder (its own task), client-renewed sources and UCM's ACME client, a superseded one,
    one under a revoked chain."""
    from services.auto_renewal_service import stored_source_in
    skipped = [_no_key(), ~stored_source_in(config['renewal_sources'])]
    from utils.cert_status import short_lived_early_condition
    return [
        *_live_until(now, EXPIRY_WINDOW_DAYS),
        ~short_lived_early_condition(now),  # A short-lived certificate is due in its last third (#477)
        ~_under_refusing_ca(),  # Renewal refuses it under a revoked CA (#479)
        true() if not config['enabled'] else or_(*skipped),
        ~_renewed_by_acme_client(),
        ~_client_renewed(),
        ~_superseded(now),
        ~_renewal_declined(config),
        ~renewed_by_responder_task(),
    ]


def _auto_renewed(config):
    """The certificates the auto-renewal pass picks up (stored key, a source it renews)."""
    if not config['enabled']:
        return false()
    from services.auto_renewal_service import stored_source_in
    return and_(~_no_key(), stored_source_in(config['renewal_sources']))


def _under_refusing_ca():
    """Its CA, by caref, has a revoked or broken own chain (CA.revoked_in_chain), which renewal
    refuses; never NULL, so its negation keeps the certificates without caref."""
    from services.cert.chain_revocation import own_chain_revoked_refids
    refids = sorted(own_chain_revoked_refids())
    return and_(Certificate.caref.isnot(None), Certificate.caref.in_(refids)) if refids else false()


def _issuer_cannot_sign(now):
    """Its CA, by refid, is offline, under a revoked chain, expired, awaiting its certificate or
    without a key (local or HSM): renewal refuses it (services/cert/renewal.py, _signing_ca)."""
    no_ca_key = and_(or_(CA.prv.is_(None), CA.prv == ''), CA.hsm_key_id.is_(None))
    return or_(_under_refusing_ca(), select(CA.id).where(
        CA.refid == Certificate.caref,
        or_(CA.offline.is_(True), CA.revoked.is_(True), CA.crt.is_(None), CA.crt == '', no_ca_key,
            CA.valid_to <= now)).exists())


def _renewal_declined(config, auto_only=False):
    """Any rejected renewal request naming the certificate in its current lifetime, whatever
    its trigger (not checked); ``auto_only`` keeps the scheduler's own requests."""
    named = literal('%"certificate_id": ', String) + cast(Certificate.id, String) + literal(',%', String)
    conditions = [
        ApprovalRequest.request_type == 'renewal', ApprovalRequest.status == 'rejected',
        ApprovalRequest.request_data.like(named),
        or_(Certificate.valid_from.is_(None), ApprovalRequest.created_at >= Certificate.valid_from)]
    if auto_only:
        conditions.append(ApprovalRequest.request_data.like('%"trigger": "auto"%'))
    exists = indexed_by(select(ApprovalRequest.id).where(*conditions), ApprovalRequest,
                        'ix_approval_requests_status_type').exists()
    ids = config.get('declined_ids')
    if ids is None:
        return exists
    # Inlined integers: no bound-parameter limit however many certificates were declined
    return and_(Certificate.id.in_(bindparam(None, ids, expanding=True, literal_execute=True)), exists)


def _and_blocked(now, config, dialect):
    return and_(*_blocked_conditions(now, config, dialect))


def _past_last_third(now, dialect):
    """The scheduler never renews before the last third of the lifetime
    (AutoRenewalService._in_renewal_window); a certificate without valid_from is taken as due."""
    if dialect == 'sqlite':
        remaining = func.julianday(Certificate.valid_to) - func.julianday(literal(now, DateTime))
        lifetime = func.julianday(Certificate.valid_to) - func.julianday(Certificate.valid_from)
    else:
        remaining = Certificate.valid_to - literal(now, DateTime)
        lifetime = Certificate.valid_to - Certificate.valid_from
    return or_(Certificate.valid_from.is_(None), remaining * 3 <= lifetime)


def _blocked_conditions(now, config, dialect):
    """Due for auto-renewal (inside days_before_expiry and the last third of its lifetime), which
    then fails on every pass because the CA cannot sign; only an automatic refusal parks it."""
    return [*_live_until(now, config['days_before_expiry']), _past_last_third(now, dialect),
            _auto_renewed(config), _issuer_cannot_sign(now), ~_renewal_declined(config, auto_only=True)]


def _replaced_since_it_failed():
    """An operator issued its successor after the failure: same names, a later end."""
    newer = _alias(Certificate, 'successor')
    exists = indexed_by(select(newer.id).where(
        *_same_names(newer), newer.valid_to > Certificate.valid_to,
        newer.created_at > select(AutoRenewalFailure.first_failed_at).where(
            AutoRenewalFailure.certificate_id == Certificate.id).scalar_subquery()),
        newer, 'ix_certificates_caref_subject_cn').exists()
    return and_(Certificate.subject_cn.isnot(None), Certificate.subject_cn != '', exists)


def _failed_conditions(now, config, dialect):
    """What the scheduler could not renew, past its expiry too, while auto-renewal still takes it:
    until it is renewed, replaced, revoked, archived or its renewal rejected."""
    ids = config['failed_ids'] if 'failed_ids' in config else failed_renewal_ids(db.session)
    if not ids:
        return [false()]
    # Inlined integers, as the declined ones
    return [Certificate.id.in_(bindparam(None, ids, expanding=True, literal_execute=True)),
            holds_certificate(), Certificate.revoked.is_(False), _not_archived(), _auto_renewed(config),
            ~_and_blocked(now, config, dialect), ~_renewal_declined(config, auto_only=True), ~_replaced_since_it_failed()]


def _declined_conditions(now, config, dialect):
    """Precedence auto_renewal_blocked > auto_renewal_failed > renewal_declined: a certificate is queued once."""
    return [*_live_until(now, EXPIRY_WINDOW_DAYS), _renewal_declined(config), ~_superseded(now),
            ~_and_blocked(now, config, dialect), ~and_(*_failed_conditions(now, config, dialect))]


def _client_overdue_conditions(now, config):
    """A client-renewed certificate its client has not replaced a week before expiry."""
    return [*_live_until(now, CLIENT_RENEWAL_OVERDUE_DAYS), _client_renewed(), ~_superseded(now),
            ~_renewal_declined(config)]


def _short_label(kind, label):
    if label and kind in ('acme_order_failed', 'acme_client_renewal_failed', 'acme_client_order_failed'):
        import json
        try:
            values = json.loads(label)
            names = [v.get('value') if isinstance(v, dict) else v for v in values]
            label = ', '.join(str(n) for n in names if n)
        except (TypeError, ValueError, AttributeError):
            pass
    if kind == 'scep_request_pending':
        # Its common name, as the list of the requests and the other rows; the whole subject without one
        from utils.dn_parse import stored_dn_common_name
        label = stored_dn_common_name(label) or label
    return (label or '')[:200]


def allowed(table, permissions):
    """The names of *table* a caller holding *permissions* may see (None: no restriction)."""
    from auth.unified import has_permission
    return {name for name in table if permissions is None or has_permission(table[name], permissions)}


def _queue_scope(scope):
    """``(visible kinds, {kind: CA ids})`` for a caller whose ``scope(permission)`` answers as
    ``auth.ca_scope.scope_of`` does: ALL, or the frozenset of CA ids (empty: not held)."""
    from auth.ca_scope import ALL
    visible, scoped = [], {}
    for kind in QUEUE_KINDS:
        held = scope(KIND_SCOPE[kind])
        if held is ALL:
            visible.append(kind)
        elif held:
            visible.append(kind)
            scoped[kind] = held
    return tuple(visible), scoped


def _places(queue):
    """The place of each row, from 1: critical first, then by due date."""
    # An expired trust anchor stays critical but sorts after every other critical entry, newest first
    lapsed = and_(queue.c.kind == 'truststore_expiring', queue.c.rank == 0)
    return func.row_number().over(order_by=(
        queue.c.rank, case((lapsed, 1), else_=0), case((lapsed, None), else_=queue.c.due_at),
        case((lapsed, queue.c.due_at)).desc(), queue.c.kind, queue.c.id))


@cached_scope  # the CA list and the chain walks are read once for all the kinds
def work_queue(session, limit, now=None, kinds=None, permissions=None, scope=None):
    """Items to act on, critical first then by due date (expired trust anchors after the
    other critical items, latest expiry first), and the total per kind.
    *kinds* restricts the items (not the counts) to those kinds; a kind that needs a
    permission *permissions* lacks is neither listed nor counted. *scope* (a request's
    ``scope_of``) decides instead, kind by kind after KIND_SCOPE (#464)."""
    now = now or utc_now()
    scoped = None
    if scope is not None:
        visible, scoped = _queue_scope(scope)
    else:
        hidden = set(KIND_PERMISSION) - allowed(KIND_PERMISSION, permissions)
        visible = tuple(k for k in QUEUE_KINDS if k not in hidden)
    from services.crl.content import cas_to_publish
    from services.notification.reach import alert_problem
    unpublished = cas_to_publish(now) if 'revocation_unpublished' in visible else {}
    alerts = alert_problem() if 'alert_email_failing' in visible else None
    queue = _queue_union(now, session.get_bind().dialect.name, visible, scoped, unpublished, alerts)
    counts = {kind: 0 for kind in QUEUE_KINDS}
    if queue is None:
        return {'items': [], 'counts': counts, 'total': 0,
                'filter_hints': {kind: {'renewal': kind} for kind in RENEWAL_KINDS}}
    place = _places(queue)
    page = select(queue, place.label('place'))
    if kinds is not None:
        page = page.where(queue.c.kind.in_(list(kinds)))
    page = page.order_by(place).limit(limit).subquery('page')
    # One read of the union for both: the page, then one row per kind (place 0, its count as id)
    per_kind = select(queue.c.kind, null(), func.count(), null(), null(), literal_column('0')).group_by(queue.c.kind)
    both = union_all(select(page), per_kind).subquery('both')
    if session.get_bind().dialect.name == 'postgresql':
        # Seconds of JIT on a large table: a pooler in transaction mode may have lost the session's setting
        session.execute(text(JIT_OFF_IN_TRANSACTION))
    rows = []
    for row in session.execute(select(both).order_by(both.c.place)):
        if row.place:
            rows.append(row)
        else:
            counts[row.kind] = row.id
    # A binding's link names the certificate holding it: one lookup for the page shown
    binding_ids = [r.id for r in rows if r.kind == 'deploy_binding_left_behind']
    held_by = dict(session.execute(select(DeployBinding.id, DeployBinding.certificate_id)
                                   .where(DeployBinding.id.in_(binding_ids))).all()) if binding_ids else {}
    items = [{
        'kind': r.kind, 'tier': 'critical' if r.rank == 0 else 'warning', 'id': r.id,
        'label': _short_label(r.kind, r.label), 'due_at': utc_isoformat(r.due_at),
        'href_hint': _HREF[r.kind].format(id=r.id, certificate_id=held_by.get(r.id, '')),
    } for r in rows]
    behind = {i['id']: i for i in items if i['kind'] == 'revocation_unpublished'}
    if behind:
        from services.crl.failures import signing_blocks
        for ca_id, cause in signing_blocks(session.execute(select(CA).where(CA.id.in_(behind))).scalars().all()).items():
            behind[ca_id].update(count=unpublished[ca_id][0], cause=cause or 'not_signed_yet')
    crls = [i for i in items if i['kind'] in ('revocation_unpublished', 'crl_due', 'crl_missing')]
    if crls:
        able = set(session.execute(select(CA.id).where(CA.id.in_([i['id'] for i in crls]), *_can_publish())).scalars())
        for item in crls:
            item['can_publish'] = item['id'] in able
    # The rows are already those of the caller's read:approvals scope: nothing more is named
    asked = {i['id']: i for i in items if i['kind'] == 'approval_pending'}
    if asked:
        for request in session.execute(select(ApprovalRequest).options(joinedload(ApprovalRequest.requester))
                                       .where(ApprovalRequest.id.in_(asked))).scalars():
            asked[request.id]['request'] = request.naming()
    from auth.unified import has_permission
    name_causes(session, items, bool(scope('read:deploy')) if scope is not None
                else permissions is None or has_permission('read:deploy', permissions))
    for item in items:
        if item['kind'] == 'alert_email_failing':
            item.update(reason=alerts['reason'], cause=alerts['error'])
    return {'items': items, 'counts': counts, 'total': sum(counts.values()),
            'filter_hints': {kind: {'renewal': kind} for kind in RENEWAL_KINDS}}


# ------------------------------------------------------------ revocation

REVOCATION_STATES = ('missing', 'stale', 'current', 'no_cdp', 'incomplete')


def revocation_coverage(session, limit, now=None, where=()):
    """The active CAs by what they publish: a current CRL, a stale or missing one (the queue's
    ``crl_due`` critical and ``crl_missing``), one that misses a revocation (``revocation_unpublished``),
    or no distribution point; then the CAs with a distribution point, missing first, then the
    incomplete ones, stale by oldest ``next_update``, then the next due.
    *where*: conditions on CA, the caller's scope (#464)."""
    now = now or utc_now()
    latest = latest_full_crl()
    cdp = CA.cdp_enabled.is_(True)
    missing = and_(cdp, latest.c.next_update.is_(None))
    from services.crl.content import cas_to_publish
    behind = sorted(cas_to_publish(now))
    incomplete = and_(cdp, latest.c.next_update.isnot(None), CA.id.in_(behind))
    stale = and_(cdp, latest.c.next_update < now, CA.id.notin_(behind))
    current = and_(cdp, latest.c.next_update >= now, CA.id.notin_(behind))
    count_if = lambda cond: func.coalesce(func.sum(case((cond, 1), else_=0)), 0)  # noqa: E731
    base = lambda *cols: (select(*cols).select_from(CA)  # noqa: E731
                          .outerjoin(latest, latest.c.ca_id == CA.id).where(_active_ca(now), *where))
    row = session.execute(base(func.count(), count_if(current), count_if(stale), count_if(missing),
                               count_if(~cdp), count_if(CA.ocsp_enabled.is_(True)), count_if(incomplete))).one()
    total, n_current, n_stale, n_missing, n_no_cdp, n_ocsp, n_incomplete = (int(n) for n in row)
    state = case((latest.c.next_update.is_(None), 0), (CA.id.in_(behind), 4), (latest.c.next_update < now, 1), else_=2)
    rank = case((state == 0, 0), (state == 4, 1), (state == 1, 2), else_=3)
    publishes = and_(*_can_publish())
    items = session.execute(base(CA.id, CA.descr, latest.c.next_update, CA.ocsp_enabled, CA.offline, publishes, state)
                            .where(cdp).order_by(rank, latest.c.next_update, CA.id).limit(limit)).all()
    return {
        'total': total, 'current': n_current, 'stale': n_stale, 'missing': n_missing, 'no_cdp': n_no_cdp,
        'incomplete': n_incomplete, 'ocsp_enabled': n_ocsp, 'to_publish': n_stale + n_missing + n_incomplete,
        'items': [{
            'ca_id': ca_id, 'name': name, 'state': REVOCATION_STATES[r], 'next_update': utc_isoformat(nu),
            'ocsp_enabled': bool(ocsp), 'offline': bool(offline),
            'can_publish': bool(able), 'href_hint': _HREF['crl_due'].format(id=ca_id),
        } for ca_id, name, nu, ocsp, offline, able, r in items],
    }


# ----------------------------------------------------------------- health

def _series(dates, ok_rows, failed_rows):
    ok = {_day(d): n for d, n in ok_rows}
    failed = {_day(d): n for d, n in failed_rows}
    return [{'date': d, 'ok': ok.get(d, 0), 'failed': failed.get(d, 0)} for d in dates]


def _by_day(session, column, start, *where):
    day = utc_day(column)
    return session.execute(select(day, func.count()).where(column >= start, *where).group_by(day)).all()


def _last(session, column, status_column, *where):
    row = session.execute(select(column, status_column).where(*where)
                          .order_by(column.desc()).limit(1)).first()
    return (row[0], row[1]) if row else (None, None)


def _audit_status(success):
    return None if success is None else ('ok' if success else 'failed')


def _acme_health(session, start, dates):
    acme = AuditLog.action.startswith('acme.', autoescape=True)
    day = utc_day(AuditLog.timestamp)
    rows = session.execute(select(day, AuditLog.success, func.count())
                           .where(acme, AuditLog.timestamp >= start)
                           .group_by(day, AuditLog.success)).all()
    when, success = _last(session, AuditLog.timestamp, AuditLog.success, acme)
    return {
        'basis': 'audit',
        'periods': _series(dates, [(d, n) for d, s, n in rows if s is not False],
                           [(d, n) for d, s, n in rows if s is False]),
        'last_operation_at': utc_isoformat(when), 'last_status': _audit_status(success),
    }


def _scep_health(session, start, dates):
    day = utc_day(SCEPRequest.created_at)
    rows = session.execute(select(day, SCEPRequest.status, func.count())
                           .where(SCEPRequest.created_at >= start,
                                  SCEPRequest.status.in_(('approved', 'rejected')))
                           .group_by(day, SCEPRequest.status)).all()
    when, status = _last(session, SCEPRequest.created_at, SCEPRequest.status)
    return {
        'basis': 'requests',
        'periods': _series(dates, [(d, n) for d, s, n in rows if s == 'approved'],
                           [(d, n) for d, s, n in rows if s == 'rejected']),
        'last_operation_at': utc_isoformat(when),
        'last_status': {'approved': 'ok', 'rejected': 'failed'}.get(status, status),
    }


def _est_health(session, start, dates):
    """EST audits its server-side key generation and what it refuses to a client certificate;
    enrolments are counted as issued rows."""
    issued = and_(Certificate.source == 'est', holds_certificate(), current_condition())
    failed = and_(AuditLog.action.startswith('est_', autoescape=True), AuditLog.success.is_(False))
    ok_rows = _by_day(session, Certificate.created_at, start, issued)
    failed_rows = _by_day(session, AuditLog.timestamp, start, failed)
    ok_at, _ = _last(session, Certificate.created_at, Certificate.id, issued)
    failed_at, _ = _last(session, AuditLog.timestamp, AuditLog.id, failed)
    last = max((t for t in (ok_at, failed_at) if t is not None), default=None)
    return {
        'basis': 'issued', 'failed_basis': 'audit',
        'periods': _series(dates, ok_rows, failed_rows),
        'last_operation_at': utc_isoformat(last),
        'last_status': None if last is None else ('ok' if last == ok_at else 'failed'),
    }


def _scheduler_health():
    from services.scheduler_service import get_scheduler
    statuses = get_scheduler().get_all_tasks_status()
    by_status = {}
    stale = False
    last_run, last_status = None, None
    for status in statuses.values():
        key = status.get('last_status') or 'never'
        by_status[key] = by_status.get(key, 0) + 1
        stale = stale or bool(status.get('stale'))
        run = status.get('last_run')
        if run and (last_run is None or run > last_run):
            last_run, last_status = run, status.get('last_status')
    return {'basis': 'scheduler', 'periods': None, 'tasks': len(statuses),
            'by_status': by_status, 'stale': stale,
            'last_operation_at': last_run, 'last_status': last_status}


# No signer configured is "not configured", not a fault: the protocol answers 503 by design.
# The CA certificate signing (strict mode turned off) is a warning: its tokens fail RFC 3161 §2.3.
_TSA_QUIET = ('dedicated', 'no_signer')
_TSA_WARNING = ('ca_certificate',)


def _tsa_severity(state):
    return None if state in _TSA_QUIET else 'warning' if state in _TSA_WARNING else 'critical'


def _tsa_health():
    """The TSA signer's state, or None while the TSA is off. Coarse states only: no refid, no error text."""
    try:
        from services.tsa_service import (
            describe_configured_signer, tsa_ca_certificate_path_ready, tsa_is_enabled)
        if not tsa_is_enabled():
            return None
        state, reason, days_left = 'dedicated', None, None
        signer = describe_configured_signer()
        if not signer.get('configured'):
            state = 'ca_certificate' if tsa_ca_certificate_path_ready() else 'no_signer'
        elif not signer.get('usable'):
            state, reason = 'unusable', signer.get('reason') or 'invalid'
        else:
            not_after = signer.get('not_after')
            days_left = days_remaining(to_naive_utc(datetime.fromisoformat(not_after))) if not_after else None
            if days_left is not None and days_left <= TSA_SIGNER_WARN_DAYS:
                state = 'expiring'
        return {'basis': 'signer', 'periods': None, 'state': state, 'reason': reason,
                'days_left': days_left, 'alert': state not in _TSA_QUIET,
                'severity': _tsa_severity(state), 'last_operation_at': None, 'last_status': None}
    except Exception:
        # A resolver bug is exactly when the overview must not claim health
        logger.debug('TSA health check failed', exc_info=True)
        # On PostgreSQL a failed statement aborts the transaction for the rest of the request
        try:
            db.session.rollback()
        except Exception:
            pass
        return {'basis': 'signer', 'periods': None, 'state': 'unavailable', 'reason': None,
                'days_left': None, 'alert': True, 'severity': 'critical',
                'last_operation_at': None, 'last_status': None}


def _witness(state, alert=False, count=None):
    return {'basis': 'setting', 'periods': None, 'state': state, 'count': count, 'alert': alert,
            'last_operation_at': None, 'last_status': None}


def _smtp_witness():
    """Not configured is a choice; configured but off, or without port or From, is a warning."""
    from models.email_notification import SMTPConfig
    smtp = SMTPConfig.query.first()
    state = smtp.delivery_state if smtp else 'not_configured'
    return _witness(state, state in ('disabled', 'incomplete'))


def _webhooks_witness():
    from services.webhook_service import WebhookEndpoint
    total, active = db.session.execute(select(
        func.count(), func.coalesce(func.sum(case((WebhookEndpoint.enabled.is_(True), 1), else_=0)), 0)
    ).select_from(WebhookEndpoint)).one()
    if active:
        return _witness('active', count=int(active))
    return _witness('none_active', True, total) if total else _witness('not_configured', count=0)


def _auto_renewal_witness():
    return _witness('enabled' if _renewal_config()['enabled'] else 'disabled')


def _in_read_scope(items):
    """The CAs under read:cas, the certificates of the CAs under read:certificates (#464);
    every row outside a request."""
    from flask import has_request_context
    from auth.ca_scope import ALL, read_scope_of, scope_condition
    if not has_request_context():
        return items
    cas, certificates = read_scope_of('read:cas'), read_scope_of('read:certificates')
    ids = [i['id'] for i in items if i['type'] == 'certificate']
    if certificates is ALL or not ids:
        readable = set(ids) if certificates else set()
    else:
        readable = set()
        for start in range(0, len(ids), 500):
            readable.update(db.session.scalars(select(Certificate.id).where(
                Certificate.id.in_(ids[start:start + 500]), scope_condition(certificates))))
    return [i for i in items if (i['id'] in readable if i['type'] == 'certificate'
                                 else cas is ALL or i['id'] in cas)]


def _strict_readers_witness():
    """Stored certificates and CAs strict X.509 readers refuse (services.strict_reader_inventory)."""
    from services.strict_reader_inventory import cached_inventory
    items = _in_read_scope(cached_inventory())
    witness = _witness('found' if items else 'ok', bool(items), len(items))
    witness['items'] = items[:STRICT_READERS_MAX_ITEMS]
    return witness


_WITNESSES = {'smtp': _smtp_witness, 'webhooks': _webhooks_witness, 'auto_renewal': _auto_renewal_witness,
              'strict_readers': _strict_readers_witness}


def witness_health(name, session):
    """One witness; a read that fails says ``unavailable`` rather than vanish (it would read as a missing permission)."""
    try:
        return _WITNESSES[name]()
    except Exception as exc:
        # The exception text may hold secrets: only its class is logged
        logger.warning('%s witness unavailable: %s', name, type(exc).__name__)
        session.rollback()
        return _witness('unavailable', True)


def protocol_health(session, days, now=None, permissions=None):
    """Per protocol, ``days`` UTC calendar days of ok/failed counts, oldest first. The mail,
    webhook and auto-renewal witnesses go only to a caller holding the setting's read right."""
    now = now or utc_now()
    start, dates = _window(days, now)
    series = {'acme': _acme_health, 'scep': _scep_health, 'est': _est_health}
    shown = allowed(PROTOCOL_PERMISSION, permissions)
    protocols = {name: read(session, start, dates) for name, read in series.items() if name in shown}
    protocols['scheduler'] = _scheduler_health()
    tsa = _tsa_health()
    if tsa is not None:
        protocols['tsa'] = tsa
    for name in allowed(WITNESS_PERMISSION, permissions):
        protocols[name] = witness_health(name, session)
    return {'days': days, 'from': dates[0], 'to': dates[-1], 'protocols': protocols}


# ------------------------------------------------------------- compliance

def _lifetime_exceeds(dialect, days):
    if dialect == 'sqlite':
        return func.julianday(Certificate.valid_to) - func.julianday(Certificate.valid_from) >= days + 1
    return Certificate.valid_to - Certificate.valid_from >= timedelta(days=days + 1)


def live_conditions(now):
    """The set every compliance counter is taken over (and the list's ``live`` filter)."""
    return [holds_certificate(), Certificate.revoked.is_(False), _not_archived(),
            or_(Certificate.valid_to.is_(None), Certificate.valid_to > now)]


def weak_rsa_condition(bits=RSA_MIN_BITS):
    return and_(Certificate.key_algo.like('RSA%'), Certificate.key_bits < bits)


def weak_hash_condition(hashes=WEAK_SIG_HASHES):
    return Certificate.sig_hash.in_(list(hashes))


def server_condition():
    templates = select(CertificateTemplate.id).where(CertificateTemplate.template_type == 'web_server')
    return or_(Certificate.cert_type == 'server_cert', Certificate.template_id.in_(templates))


def long_server_condition(dialect, days=SERVER_LIFETIME_MAX_DAYS):
    return and_(server_condition(), lifetime_over_condition(dialect, days))


def lifetime_over_condition(dialect, days):
    return and_(Certificate.valid_from.isnot(None), Certificate.valid_to.isnot(None),
                _lifetime_exceeds(dialect, days))


def no_key_condition():
    return _no_key()


# Counter name -> list filter that reproduces it (the list ANDs ``live`` with the rest)
COMPLIANCE_LIST_FILTERS = {
    'rsa_below_3072': {'live': 'true', 'key_algo_prefix': 'RSA', 'key_bits_below': str(RSA_MIN_BITS)},
    'weak_signature_hash': {'live': 'true', 'sig_hash': list(WEAK_SIG_HASHES)},
    'server_lifetime_over_398_days': {'live': 'true', 'server': 'true',
                                      'lifetime_over_days': str(SERVER_LIFETIME_MAX_DAYS)},
    'incomplete_chain': {'live': 'true', 'incomplete_chain': 'true'},
    'no_private_key': {'live': 'true', 'no_key': 'true'},
}
RENEWAL_KINDS = ('manual_renewal_due', 'client_renewal_overdue', 'auto_renewal_blocked', 'renewal_declined',
                 'auto_renewal_failed')


def renewal_conditions(kind, now, config, dialect):
    """The rows of one certificate queue kind: the queue and the list's ``renewal`` filter.
    *config* comes from renewal_inputs(); the auto-renewal settings alone give the same rows, slower."""
    if kind == 'manual_renewal_due':
        return _manual_renewal_conditions(now, config)
    if kind == 'client_renewal_overdue':
        return _client_overdue_conditions(now, config)
    if kind == 'auto_renewal_blocked':
        return _blocked_conditions(now, config, dialect)
    if kind == 'renewal_declined':
        return _declined_conditions(now, config, dialect)
    if kind == 'auto_renewal_failed':
        return _failed_conditions(now, config, dialect)
    raise ValueError(kind)


_BOOL = ('1', 'true', 'yes')
# Bounds keep a number inside what both backends bind and timedelta holds: beyond them, 400 and not 500
MAX_KEY_BITS_FILTER = 1_000_000
MAX_LIFETIME_DAYS_FILTER = 100_000


def certificate_list_conditions(args, dialect, now=None):
    """Conditions for the list filters in *args* (a werkzeug MultiDict); ValueError on a bad value."""
    now = now or utc_now()
    conditions = []

    def number(name, maximum):
        raw = args.get(name)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f'{name} must be a whole number') from None
        if not 0 <= value <= maximum:
            raise ValueError(f'{name} must be between 0 and {maximum}')
        return value

    def moment(name):
        try:
            return to_naive_utc(datetime.fromisoformat(args.get(name)))
        except (TypeError, ValueError):
            raise ValueError(f'{name} must be an ISO 8601 date or date and time') from None

    def flag(name):
        raw = args.get(name)
        if raw is None:
            return False
        if raw.lower() not in _BOOL + ('0', 'false', 'no'):
            raise ValueError(f'{name} must be true or false')
        return raw.lower() in _BOOL

    if flag('live'):
        conditions += live_conditions(now)
    if flag('no_key'):
        conditions.append(no_key_condition())
    if flag('incomplete_chain'):
        conditions.append(orphan_condition())
    if flag('chain_revoked'):
        from services.cert.chain_revocation import chain_revoked_bucket
        conditions.append(chain_revoked_bucket(now))
    if flag('server'):
        conditions.append(server_condition())
    if 'key_algo' in args:
        conditions.append(Certificate.key_algo.in_(args.getlist('key_algo')))
    if 'key_algo_prefix' in args:
        prefix = args.get('key_algo_prefix')
        if not prefix.isalnum():
            raise ValueError('key_algo_prefix must be alphanumeric')
        conditions.append(Certificate.key_algo.like(f'{prefix}%'))
    if 'key_bits_below' in args:
        conditions.append(Certificate.key_bits < number('key_bits_below', MAX_KEY_BITS_FILTER))
    if 'sig_hash' in args:
        conditions.append(weak_hash_condition(args.getlist('sig_hash')))
    if 'lifetime_over_days' in args:
        conditions.append(lifetime_over_condition(dialect, number('lifetime_over_days', MAX_LIFETIME_DAYS_FILTER)))
    # Half-open interval in UTC, so consecutive days or weeks never share a certificate
    if 'expires_from' in args:
        conditions.append(Certificate.valid_to >= moment('expires_from'))
    if 'expires_to' in args:
        conditions.append(Certificate.valid_to < moment('expires_to'))
    if 'created_from' in args:
        conditions.append(Certificate.created_at >= moment('created_from'))
    if 'created_to' in args:
        conditions.append(Certificate.created_at < moment('created_to'))
    if 'renewal' in args:
        kinds = args.getlist('renewal')
        bad = [k for k in kinds if k not in RENEWAL_KINDS]
        if bad:
            raise ValueError(f"Unknown renewal kind: {', '.join(bad)}")
        config = renewal_inputs(now)
        conditions.append(or_(*[and_(*renewal_conditions(k, now, config, dialect)) for k in kinds]))
    if 'validation_type' in args:
        conditions.append(validation_type_condition(args.getlist('validation_type')))
    # The effective tag of the issuing CA (#499), '' for none; an unknown tag matches nothing
    if 'ca_tag' in args:
        from services.ca.tags import certificate_condition
        conditions.append(certificate_condition(args.getlist('ca_tag')))
    return conditions


VALIDATION_TYPE_FILTERS = ('dv', 'ov', 'iv', 'ev', 'none')


def validation_type_condition(values):
    """The stored CA/B Forum type is one of *values* (``none``: no type); ValueError on another value."""
    kinds = [str(v).strip().lower() for v in values]
    bad = [v for v, k in zip(values, kinds) if k not in VALIDATION_TYPE_FILTERS]
    if bad:
        raise ValueError(f"validation_type must be one of {', '.join(VALIDATION_TYPE_FILTERS)}: "
                         f"{', '.join(repr(v) for v in bad)}")
    named = [k for k in kinds if k != 'none']
    parts = ([Certificate.validation_type.in_(named)] if named else []) + \
        ([Certificate.validation_type.is_(None)] if 'none' in kinds else [])
    return or_(*parts)


def _list_filter(hint):
    return {'filter_hint': hint, 'filter_available': hint is not None}


# The set both compliance routes report on, as they publish it
POPULATION = {'definition': 'active', 'criteria': ['issued', 'not_revoked', 'not_archived', 'not_expired'],
              'filter_hint': {'live': 'true'}}


def _compliance_rules(dialect):
    return {'rsa_below_3072': weak_rsa_condition(), 'weak_signature_hash': weak_hash_condition(),
            'server_lifetime_over_398_days': long_server_condition(dialect),
            'incomplete_chain': orphan_condition(), 'no_private_key': no_key_condition()}


# The parts of the score, in the order of calculate_compliance_score, with their maximum
SCORE_PARTS = (('key_strength', 30), ('signature', 25), ('validity', 25), ('san', 10), ('lifetime', 10))


def score_parts(session, now, conditions, rules, extra=None):
    """The rows of *conditions* grouped by every attribute their score and the *rules* depend on
    (key, signature hash, and the validity, SAN, lifetime and rule outcomes at *now*), each group
    scored once: ``[((points per SCORE_PARTS), count, {rule: 0 or 1})]``. With *extra*
    (``{name: expression}``), grouped on those too, each row ending with their values, the groups
    in the order of their first id."""
    from services import compliance_sql
    dialect = session.get_bind().dialect.name
    flag = lambda cond: case((cond, 1), else_=0)  # noqa: E731
    first = [Certificate.id.label('row_id')] if extra else []
    per_row = select(Certificate.key_algo.label('key_algo'), Certificate.key_bits.label('key_bits'),
                     Certificate.sig_hash.label('sig_hash'),
                     compliance_sql.validity_points(now).label('validity'),
                     compliance_sql.san_points().label('san'),
                     compliance_sql.lifetime_points(dialect).label('lifetime'),
                     *[flag(c).label(name) for name, c in rules.items()],
                     *[value.label(name) for name, value in (extra or {}).items()], *first
                     ).select_from(Certificate).where(*conditions).subquery()
    keys = [c for c in per_row.c if c.name != 'row_id']
    order = [func.min(per_row.c.row_id).label('first_id')] if extra else []
    grouped = select(*keys, func.count().label('n'), *order).group_by(*keys).subquery()
    g = grouped.c
    parts = (compliance_sql.key_points(g.key_algo, g.key_bits), compliance_sql.signature_points(g.sig_hash),
             g.validity, g.san, g.lifetime)
    names = [*rules, *(extra or {})]
    statement = select(*parts, g.n, *[g[name] for name in names])
    if extra:
        statement = statement.order_by(g.first_id)
    at = len(parts)
    out = []
    for r in session.execute(statement).all():
        values = r[at + 1:]
        group = (tuple(int(v) for v in r[:at]), int(r[at]),
                 dict(zip(rules, (int(v) for v in values[:len(rules)]), strict=True)))
        if extra:
            group += (dict(zip(extra, values[len(rules):], strict=True)),)
        out.append(group)
    return out


def score_groups(session, now, *where):
    """The live certificates' ``[(score, count, {rule: 0 or 1})]``. The score is not stored, it
    moves with now."""
    rules = _compliance_rules(session.get_bind().dialect.name)
    groups = score_parts(session, now, (*live_conditions(now), *where), rules)
    return [(sum(parts), n, flags) for parts, n, flags in groups]


def _scored(session, now, where=()):
    """Over the live certificates: count, average score, per-grade counts, rule counters, compliant."""
    from services.compliance_sql import GRADE_THRESHOLDS, grade_of
    count = score_sum = compliant = 0
    counters = dict.fromkeys(_compliance_rules(session.get_bind().dialect.name), 0)
    distribution = dict.fromkeys((grade for _, grade in GRADE_THRESHOLDS), 0)
    for score, n, flags in score_groups(session, now, *where):
        count += n
        score_sum += score * n
        distribution[grade_of(score)] += n
        for name, hit in flags.items():
            counters[name] += hit * n
        # A rule whose test is NULL is no deviation, as its counter does not count it
        if not any(flags.values()):
            compliant += n
    # Python's round, as the score was averaged before it moved to SQL
    average = round(score_sum / count) if count else 0
    return count, average, distribution, counters, compliant


def compliance_score(session, now=None, where=()):
    """Average score and grade distribution over the live certificates (``/certificates/compliance``),
    narrowed by the conditions ``where`` (the caller's CA scope)."""
    count, average, distribution, _, _ = _scored(session, now or utc_now(), where)
    return {'average_score': average, 'distribution': distribution, 'total': count,
            'population': {**POPULATION, 'count': count}}


def compliance_summary(session, now=None, where=()):
    """Counters over the live issued certificates, each with the list filter it stands for,
    the certificates under no counter (``compliant``) and the score over the same set.
    *where*: conditions on Certificate, the caller's scope (#464)."""
    from services.compliance_sql import grade_of
    now = now or utc_now()
    count, average, distribution, counters, compliant = _scored(session, now, where)
    algos = session.execute(select(Certificate.key_algo, func.count()).where(*live_conditions(now), *where)
                            .group_by(Certificate.key_algo).order_by(func.count().desc())).all()
    return {
        'total': count,
        'population': {**POPULATION, 'count': count},
        'compliant': compliant,
        'score': {'average': average, 'grade': grade_of(average) if count else None,
                  'distribution': distribution},
        'by_key_algorithm': [{'key_algo': algo, 'count': n, **_list_filter(
            {'live': 'true', 'key_algo': algo} if algo is not None else None)} for algo, n in algos],
        'counters': {name: {'count': n, **_list_filter(COMPLIANCE_LIST_FILTERS[name])}
                     for name, n in counters.items()},
    }


# --------------------------------------------------------------- issuance

def _per_ca_day(session, column, start, where=()):
    """``(caref, ca id, ca name, day, count)`` of the rows whose ``column`` falls in the window."""
    day = utc_day(column)
    return session.execute(
        select(Certificate.caref, CA.id, CA.descr, day, func.count())
        .select_from(Certificate).outerjoin(CA, CA.refid == Certificate.caref)
        .where(holds_certificate(), current_condition(), column >= start, *where)
        .group_by(Certificate.caref, CA.id, CA.descr, day)).all()


# The overview's emission flow groups the sources so; any other source, unset included, is manual
FLOW_GROUPS = {'acme': ('acme', 'acme_client', 'letsencrypt'), 'scep': ('scep',), 'est': ('est',),
               'wstep': ('wstep',), 'import': ('import',)}
FLOW_ORDER = (*FLOW_GROUPS, 'manual')
_FLOW_GROUP_OF = {source: group for group, sources in FLOW_GROUPS.items() for source in sources}


def _flow_counts(session, start, end=None, by_day=True, where=()):
    """``(day or None, source, n)`` of the issuances (``created_at``) and in-place renewals
    (``renewed_at``) in [start, end), one statement."""
    source = func.coalesce(Certificate.source, 'manual')
    parts = []
    for column in (Certificate.created_at, Certificate.renewed_at):
        bounds = [column >= start] + ([column < end] if end is not None else [])
        day = utc_day(column) if by_day else literal_column('NULL')
        parts.append(select(day.label('day'), source.label('source'))
                     .where(holds_certificate(), current_condition(), *bounds, *where))
    events = union_all(*parts).subquery()
    return session.execute(select(events.c.day, events.c.source, func.count())
                           .group_by(events.c.day, events.c.source)).all()


def _flow(session, days, start, dates, where=()):
    """Issuances and in-place renewals per UTC day and source group, and the same totals over the
    ``days`` before the window (a certificate renewed in both counts in the later one only)."""
    zero = lambda: dict.fromkeys(FLOW_ORDER, 0)  # noqa: E731
    per_day = {d: zero() for d in dates}
    for d, source, n in _flow_counts(session, start, where=where):
        if _day(d) in per_day:
            per_day[_day(d)][_FLOW_GROUP_OF.get(source, 'manual')] += n
    previous_start = start - timedelta(days=days)
    previous = zero()
    for _, source, n in _flow_counts(session, previous_start, start, by_day=False, where=where):
        previous[_FLOW_GROUP_OF.get(source, 'manual')] += n
    by_group = zero()
    for counts in per_day.values():
        for group, n in counts.items():
            by_group[group] += n
    return {
        'groups': {**{g: list(s) for g, s in FLOW_GROUPS.items()}, 'manual': None},
        'periods': [{'date': d, **per_day[d], 'total': sum(per_day[d].values())} for d in dates],
        'by_group': by_group, 'total': sum(by_group.values()),
        'previous': {'from': previous_start.date().isoformat(),
                     'to': (start.date() - timedelta(days=1)).isoformat(),
                     'by_group': previous, 'total': sum(previous.values())},
    }


def issuance(session, days, now=None, where=()):
    """Per CA and per UTC day, certificates issued (``created_at``) and renewed in place
    (``renewed_at``: the last renewal of each certificate, so one renewed several times in
    the window counts once); the total per source counts issuances only. *where*: conditions
    on Certificate, the caller's scope (#464)."""
    now = now or utc_now()
    start, dates = _window(days, now)
    source = func.coalesce(Certificate.source, 'manual')
    by_source = {s: n for s, n in session.execute(
        select(source, func.count()).where(
            holds_certificate(), current_condition(), Certificate.created_at >= start, *where)
        .group_by(source))}
    per_ca = {}
    for counter, column in (('issued', Certificate.created_at), ('renewed', Certificate.renewed_at)):
        for caref, ca_id, name, d, n in _per_ca_day(session, column, start, where):
            entry = per_ca.setdefault(caref, {'caref': caref, 'ca_id': ca_id, 'ca_name': name,
                                              'issued': {}, 'renewed': {}})
            entry[counter][_day(d)] = n
    by_ca = []
    for entry in per_ca.values():
        issued, renewed = entry.pop('issued'), entry.pop('renewed')
        entry['periods'] = [{'date': d, 'issued': issued.get(d, 0), 'renewed': renewed.get(d, 0)}
                            for d in dates]
        entry['issued'], entry['renewed'] = sum(issued.values()), sum(renewed.values())
        entry['total'] = entry['issued'] + entry['renewed']
        by_ca.append(entry)
    by_ca.sort(key=lambda e: (-e['total'], e['ca_name'] or ''))
    return {'days': days, 'from': dates[0], 'to': dates[-1], 'by_ca': by_ca,
            'by_source': by_source, 'total': sum(by_source.values()),
            'renewed': sum(e['renewed'] for e in by_ca), 'flow': _flow(session, days, start, dates, where)}
