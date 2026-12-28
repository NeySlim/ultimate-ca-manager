"""Certificate status buckets, defined once.

Two views coexist, on purpose:

- The certificates page **partitions**: valid, expiring, expired, revoked,
  no overlap. Every card is a filter, so a count and the list behind it have
  to agree exactly (``api/v2/certificates/stats.py`` and ``cert_list.py``).
  The page and the dashboard add a fifth bucket, chain_revoked, and read valid
  and expiring outside a revoked chain (``services/cert/chain_revocation``).
- The Prometheus metrics report the **lifecycle state**, valid, expired or
  revoked, and publish "expiring within N days" as a window over the valid
  ones: a certificate about to expire is still valid, which is what an
  operator watches for. The dashboard partitions like the certificates
  page, its status chart linking each slice to the matching filter.

What both share is the set they count: rows that actually hold a
certificate. A row holding only a signing request is a pending request,
reported on its own, and counting it as a certificate double-counts it
against the pending figure shown next to it.
"""
from datetime import timedelta

from sqlalchemy import and_, case, false, func, or_, select

from models import Certificate
from utils.datetime_utils import utc_now

EXPIRY_WINDOW_DAYS = 30


# --------------------------------------------------------------- vocabulary
#
# Two spellings of the same idea coexist, and neither is going away:
#
# * ``models/certificate.py`` publishes ``valid`` / ``expiring`` /
#   ``expired`` / ``revoked`` -- lowercase, and every certificate screen
#   keys its badge maps on them;
# * ``models/ca.py`` publishes ``Active`` / ``Pending`` / ``Revoked`` /
#   ``Expired`` -- capitalised, and every CA screen compares against those.
#
# They are namespace-partitioned and internally consistent, so the casing is
# a wart rather than a bug *as long as nothing crosses*. What crossed was the
# query parameter: the listings compared ``request.args`` against the
# lowercase literals with ``==`` and said nothing when a value matched none
# of them. ``?status=Expired`` -- the CA spelling, and the obvious guess for
# anyone reading the CA half of the API -- left ``/api/v2/certificates`` with
# an empty condition list, the ``if conditions:`` guard then skipped the
# filter, and the caller received every certificate instead of the expired
# ones. The same value returned nothing at all from
# ``/api/v2/user-certificates``.
#
# So the filters take either spelling and refuse a word that is neither,
# which is the part that could not stay silent: a filter that turns itself
# off hands back more than was asked for.

CERTIFICATE_STATUS_FILTERS = (
    'valid', 'expiring', 'expired', 'revoked', 'orphan', 'archived')

# No orphan or archived here: a user certificate's row is its authentication
# certificate, and neither state is computed for it.
USER_CERTIFICATE_STATUS_FILTERS = ('valid', 'expiring', 'expired', 'revoked', 'chain_revoked')

SSH_CERTIFICATE_STATUS_FILTERS = ('valid', 'expiring', 'expired', 'revoked')

SCEP_REQUEST_STATUS_FILTERS = ('pending', 'approved', 'rejected')


def normalize_status_filters(values, vocabulary):
    """``(canonical_names, unrecognised)`` for the requested statuses.

    Case and surrounding space are not the question being asked, so they are
    settled here. Anything left over is handed back rather than dropped, so
    the route can refuse instead of quietly answering something else.
    """
    known = {name.lower(): name for name in vocabulary}
    names = []
    unknown = []
    for value in values or []:
        key = str(value).strip().lower()
        if key in known:
            if known[key] not in names:
                names.append(known[key])
        else:
            unknown.append(value)
    return names, unknown


def unknown_status_message(unknown, vocabulary):
    return (
        'Unknown status filter: ' + ', '.join(repr(v) for v in unknown)
        + '; accepted values: ' + ', '.join(vocabulary))


def holds_certificate(model=None):
    """Condition for "this row holds a certificate".

    Absent and empty both mean "none": a pending request is stored with no
    certificate, and some paths write the empty string for the same state
    (the CA table uses it as its sentinel). Testing only for absent left the
    empty ones counted as certificates in one view and as pending requests
    in the next.
    """
    model = model or Certificate
    return and_(model.crt.isnot(None), model.crt != '')


def awaits_certificate(model=None):
    """Complement of holds_certificate: no certificate yet."""
    model = model or Certificate
    return or_(model.crt.is_(None), model.crt == '')


def holds_request(model=None):
    """Condition for "this row holds a signing request".

    Same reading as holds_certificate: absent and empty both mean none. A
    row with an empty request was listed as a pending request while the
    dashboard, which already excluded it, counted something else.
    """
    model = model or Certificate
    return and_(model.csr.isnot(None), model.csr != '')


def _in_scope(scope):
    """Condition of a ``scope=`` value (auth.ca_scope: ``ALL`` or a set of CA ids) on the CA."""
    from auth.ca_scope import scope_condition
    return scope_condition(scope)


def pending_condition(*, scope, owner=None):
    """Condition of :func:`pending_requests`: a limited ``scope`` keeps the requests ``owner`` created."""
    from auth.ca_scope import ALL
    pending = and_(holds_request(), awaits_certificate())
    if scope is ALL:
        return pending
    _in_scope(scope)  # a value of any other kind is refused here too
    if not scope or not owner:
        return false()
    return and_(pending, Certificate.created_by == owner)


def pending_requests(query=None, *, scope, owner=None):
    """Rows holding a request and still waiting for their certificate.

    The exact complement of :func:`issued_certificates` among the rows that
    carry a request, so the two lists partition the records. ``scope`` is
    required (``ALL`` for code acting for no user): a pending request has no
    CA yet, so a limited scope keeps the requests ``owner`` created.
    """
    query = query if query is not None else Certificate.query
    return query.filter(pending_condition(scope=scope, owner=owner))


def signed_requests(query=None, *, scope):
    """Rows whose request has received its certificate, signed by a CA of ``scope``."""
    query = query if query is not None else Certificate.query
    return query.filter(holds_request(), issued_condition(scope=scope))


def current_condition(model=None):
    """Not an earlier certificate of a record renewed in place: a service counts once."""
    model = model or Certificate
    return model.version_of_id.is_(None)


def names_serial(text):
    """The serial *text* spells in full (decimal, hex, colon hex), or part of it from eight digits on."""
    from utils.serial_format import serial_search_forms
    forms = Certificate.serial_number.in_(serial_search_forms(text))
    text = str(text).strip()
    return or_(forms, Certificate.serial_number.contains(text)) if len(text) >= 8 and text.isdigit() else forms


def tracked_condition():
    """A certificate whose expiry still matters to someone: a current one, or an earlier version no
    deployment proved replaced. One archived by an enrolment has its successor."""
    return or_(Certificate.archived.isnot(True),
               and_(Certificate.version_of_id.isnot(None), Certificate.replacement_deployed_at.is_(None)))


def issued_condition(*, scope, versions: bool = False):
    """Condition of :func:`issued_certificates` (archived ones included)."""
    issued = and_(holds_certificate(), _in_scope(scope))
    return issued if versions else and_(issued, current_condition())


def issued_certificates(query=None, include_archived: bool = True, *, scope, versions: bool = False):
    """Rows that hold a certificate, excluding CSR-only records, issued by a CA of ``scope``
    (required: ``ALL`` for code acting for no user, ``scope_of(permission)`` for a route). The earlier
    certificates of a renewed one are left out unless ``versions``."""
    query = query if query is not None else Certificate.query
    query = query.filter(issued_condition(scope=scope, versions=versions))
    if not include_archived:
        query = query.filter(Certificate.archived == False)  # noqa: E712
    return query


def count_rows(conditions, model=Certificate):
    """``{name: rows of *model* matching its condition}`` in one statement: each figure is the
    ``count()`` of a filter on that condition, a NULL test counting nothing as there."""
    from models import db
    sums = [func.coalesce(func.sum(case((cond, 1), else_=0)), 0) for cond in conditions.values()]
    row = db.session.execute(select(*sums).select_from(model)).one()
    return dict(zip(conditions, (int(n) for n in row), strict=True))


def revoked_condition():
    return Certificate.revoked == True  # noqa: E712


def expired_condition(now=None):
    """Past its expiry and not revoked; revoked wins over expired."""
    now = now or utc_now()
    return and_(
        Certificate.revoked == False,  # noqa: E712
        Certificate.valid_to.isnot(None),
        Certificate.valid_to <= now,
    )


def _seconds_between(later, earlier):
    """``later - earlier`` in seconds, on the engine of the session (SQLite or PostgreSQL)."""
    from models import db
    if db.session.get_bind().dialect.name == 'sqlite':
        return (func.julianday(later) - func.julianday(earlier)) * 86400
    return func.extract('epoch', later - earlier)


def short_lived_condition():
    """A short-lived certificate: notBefore to notAfter inclusive, 7 days or less. Never NULL."""
    from utils.validity import SHORT_LIVED_MAX_SECONDS
    lifetime = _seconds_between(Certificate.valid_to, Certificate.valid_from)
    return and_(Certificate.valid_from.isnot(None), Certificate.valid_to.isnot(None),
                # Half a second of slack: SQLite's julianday is a float
                lifetime < SHORT_LIVED_MAX_SECONDS - 0.5)


def short_lived_early_condition(now):
    """A short-lived (#477) certificate before the last third of its life, which is
    not « expiring » yet. Never NULL."""
    from sqlalchemy import DateTime, literal
    lifetime = _seconds_between(Certificate.valid_to, Certificate.valid_from)
    left = _seconds_between(Certificate.valid_to, literal(now, DateTime))
    return and_(short_lived_condition(), left * 3 > lifetime)


def is_short_lived_early(valid_from, valid_to, now) -> bool:
    """short_lived_early_condition for one row, in Python (the row's status)."""
    from utils.validity import SHORT_LIVED_MAX_SECONDS
    if valid_from is None or valid_to is None:
        return False
    lifetime = (valid_to - valid_from).total_seconds()
    return lifetime < SHORT_LIVED_MAX_SECONDS - 0.5 and (valid_to - now).total_seconds() * 3 > lifetime


def expiring_condition(now=None, days: int = EXPIRY_WINDOW_DAYS):
    """Inside the window and not yet expired; a short-lived certificate in its last third only."""
    now = now or utc_now()
    return and_(
        Certificate.revoked == False,  # noqa: E712
        Certificate.valid_to.isnot(None),
        Certificate.valid_to > now,
        Certificate.valid_to <= now + timedelta(days=days),
        ~short_lived_early_condition(now),
    )


def valid_condition(now=None, days: int = EXPIRY_WINDOW_DAYS, exclude_expiring: bool = True):
    """Usable today.

    With ``exclude_expiring`` the four buckets partition (five on the page and
    the dashboard, which add chain_revoked: ``sound_valid_condition``); without it the answer is the lifecycle state, where a
    certificate inside the expiry window is still valid.

    A certificate with no expiry date reads as valid on its row, so it counts
    as valid here too rather than falling outside every bucket.
    """
    now = now or utc_now()
    floor = now + timedelta(days=days) if exclude_expiring else now
    beyond = [Certificate.valid_to.is_(None), Certificate.valid_to > floor]
    if exclude_expiring:
        # Inside the window, a short-lived certificate before its last third stays valid
        beyond.append(and_(Certificate.valid_to > now, short_lived_early_condition(now)))
    return and_(
        Certificate.revoked == False,  # noqa: E712
        or_(*beyond),
    )


def orphan_condition():
    """Issued by a CA this instance no longer holds.

    A missing link is not the same as no link: a certificate that never had
    one (imported, or issued by an external CA) is not an orphan.
    """
    from models import CA, db
    known_refs = db.session.query(CA.refid).filter(CA.refid.isnot(None))
    return and_(
        Certificate.caref.isnot(None),
        Certificate.caref.notin_(known_refs),
    )
