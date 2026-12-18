"""Permissions limited to some CAs (#464): what a route declared ``ca_scoped`` filters by.

Contract for the routes (lots B1, B2) and the interface (lot C)
--------------------------------------------------------------
* ``require_auth([...], ca_scoped=True)`` lets a permission held on some CAs only pass; any other
  route refuses such a holder (403), so a route not adapted never leaks.
* ``g.permissions`` holds the permissions held on EVERY CA, never a limited one.
  ``g.ca_scope`` is ``{permission: frozenset(CA ids)}`` for the limited ones, empty on a route
  not declared ``ca_scoped`` and for an administrator.
* ``write:cas`` (never limited) holds ``read:cas`` on every CA: a limited ``read:cas`` beside it has
  no effect (``auth.unified.has_permission``, #504).
* ``scope_of(perm)`` -> ``ALL`` (held on every CA) or a ``frozenset`` of CA ids (empty: not held).
* ``certificate_filter(perm)`` -> SQL condition on ``Certificate``: its ``caref`` names a CA of
  the scope. A NULL or orphan ``caref`` passes only for ``ALL`` (certificates without a CA of UCM
  are for global holders only).
* ``ca_filter(perm)`` -> SQL condition on ``CA``.
* ``read_scope_of(perm)`` -> ``scope_of`` that also counts a limited permission on a route not
  declared ``ca_scoped``, to narrow what an answer names, or to refuse an action on a CA outside it
  (the parent of ``/parent-confirmation``); never to let an action pass.
* ``covers(scope, ca_id)`` -> whether a ``scope_of`` answer covers that CA (None: no CA of UCM).
* ``readable_certificate(cert_id, perm='read:certificates')`` -> the ``Certificate``; raises
  ``OutOfScope`` 404 ``Certificate not found`` when absent or outside the ``read:certificates``
  scope, 403 ``Insufficient permissions for this CA`` when readable but ``perm`` does not cover
  its CA.
* ``usable_ca(ca_id, perm)`` -> the ``CA`` when ``perm`` covers it (``GET /cas?for=perm`` lists it);
  raises ``OutOfScope`` 404 ``CA not found`` when absent or outside both the ``read:cas`` and the
  ``perm`` scopes, 403 ``Insufficient permissions for this CA`` when readable but not covered.
* ``OutOfScope`` is answered by the application as an RFC 9457 problem with its status and
  message (same body as the route's own not-found).
* ``scope_condition(scope)`` -> the condition of ``certificate_filter`` for a scope value
  (``ALL`` or a set of CA ids), as ``utils/cert_status`` takes it in its ``scope=`` argument;
  ``column`` names the caref of an aliased certificate instead of ``Certificate.caref``.
* ``certificate_for(cert_id, perm)`` and ``ca_for(ca_id, perm)``: what a route holding ``perm``
  acts on. Held on every CA, the route answers as before the scope (404 only when absent);
  held on some CAs, ``readable_certificate`` and ``usable_ca`` decide.
* ``hide_unreadable_related(rows, dicts)``: a list's ``related_certificate_id`` set to None where
  the partner is outside the ``read:certificates`` scope, read in one query.
* ``with_readable_related(row, data)``: the same for one serialized certificate, returned.
* ``readable_request(csr_id, perm)``: a signing request, readable when signed by a CA of the
  ``read:csrs`` scope or, still pending (no CA yet), when the caller created it.

The session payload, ``GET /api/v2/rbac/effective-permissions/<id>`` (``meta.ca_scopes``) and
the WebSocket rooms carry the same map as ``ca_scopes``: ``{permission: [CA id, ...]}``.
"""
from flask import g, has_request_context
from sqlalchemy import false, select, true


class _All:
    """Held on every CA."""

    def __repr__(self):
        return 'ALL'

    def __bool__(self):
        return True


ALL = _All()

NOT_IN_SCOPE = 'Insufficient permissions for this CA'
RELATED_OUT_OF_SCOPE = 'The related certificate is outside your scope'


class OutOfScope(Exception):
    """A 404 or a 403 that says no more than the route's own refusal."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message

    def response(self):
        from utils.response import error_response
        return error_response(self.message, self.status)


def _global_permissions():
    return (getattr(g, 'permissions', None) or []) if has_request_context() else []


def scope_of(perm):
    """``ALL`` when ``perm`` is held on every CA, else the frozenset of CA ids it covers."""
    from auth.unified import has_permission
    if has_permission(perm, _global_permissions()):
        return ALL
    scoped = (getattr(g, 'ca_scope', None) or {}) if has_request_context() else {}
    return frozenset(scoped.get(perm) or ())


def read_scope_of(perm):
    """``scope_of``, with a permission held on some CAs counted on a route not declared
    ``ca_scoped`` too: to narrow what an answer names or refuse an action, never to let one pass."""
    scope = scope_of(perm)
    if scope is ALL or scope or not has_request_context():
        return scope
    return frozenset((getattr(g, 'ca_scope_held', None) or {}).get(perm) or ())


def _covers(scope, ca_id) -> bool:
    return scope is ALL or (ca_id is not None and ca_id in scope)


def covers(scope, ca_id) -> bool:
    """Whether ``scope`` (a ``scope_of`` answer) covers the CA ``ca_id``; None is no CA of UCM."""
    return _covers(scope, ca_id)


def certificate_filter(perm):
    """Condition on Certificate: its CA is in the scope of ``perm``."""
    return scope_condition(scope_of(perm))


def scope_condition(scope, column=None):
    """Condition for a scope value: ``ALL``, or a set of CA ids that ``column`` (a certificate's
    caref, ``Certificate.caref`` by default, or that of an alias) names."""
    from models import CA, Certificate
    if scope is not ALL and not isinstance(scope, (set, frozenset)):
        raise TypeError('scope must be ALL or a set of CA ids, as scope_of(permission) returns it')
    if scope is ALL:
        return true()
    if not scope:
        return false()
    column = Certificate.caref if column is None else column
    return column.in_(select(CA.refid).where(CA.id.in_(sorted(scope))))


def ca_filter(perm):
    """Condition on CA: it is in the scope of ``perm``."""
    from models import CA
    scope = scope_of(perm)
    if scope is ALL:
        return true()
    if not scope:
        return false()
    return CA.id.in_(sorted(scope))


def _ca_id_of(cert):
    from models import CA, db
    if not cert.caref:
        return None
    return db.session.execute(select(CA.id).where(CA.refid == cert.caref)).scalar()


def readable_certificate(cert_id, perm='read:certificates'):
    """The certificate ``cert_id`` when the caller may read it and ``perm`` covers its CA."""
    from models import Certificate, db
    cert = (db.session.get(Certificate, cert_id)
            if isinstance(cert_id, int) and not isinstance(cert_id, bool) else None)
    if cert is None:
        raise OutOfScope(404, 'Certificate not found')
    ca_id = _ca_id_of(cert)
    if not _covers(scope_of('read:certificates'), ca_id):
        raise OutOfScope(404, 'Certificate not found')
    if perm != 'read:certificates' and not _covers(scope_of(perm), ca_id):
        raise OutOfScope(403, NOT_IN_SCOPE)
    return cert


def usable_ca(ca_id, perm):
    """The CA ``ca_id`` when ``perm`` covers it. A CA seen through neither ``read:cas`` nor
    ``perm`` answers as an absent one (404); one read but not covered by ``perm``, 403."""
    from models import CA, db
    ca = db.session.get(CA, ca_id) if isinstance(ca_id, int) and not isinstance(ca_id, bool) else None
    if ca is None:
        raise OutOfScope(404, 'CA not found')
    if _covers(scope_of(perm), ca.id):
        return ca
    if perm == 'read:cas' or not _covers(scope_of('read:cas'), ca.id):
        raise OutOfScope(404, 'CA not found')
    raise OutOfScope(403, NOT_IN_SCOPE)


def covers_certificate(cert, perm) -> bool:
    """Whether ``perm`` reaches the CA of ``cert`` (a NULL or orphan ``caref``: global holders only)."""
    scope = scope_of(perm)
    return scope is ALL or (bool(scope) and _covers(scope, _ca_id_of(cert)))


def hide_unreadable_related(rows, dicts):
    """Clears ``related_certificate_id`` in ``dicts`` (serialized ``rows``, same order) where the
    caller may not read the partner; one query for the whole page."""
    from models import Certificate, db
    if scope_of('read:certificates') is ALL:
        return dicts
    wanted = sorted({row.related_certificate_id for row in rows if row.related_certificate_id is not None})
    readable = set(db.session.execute(
        select(Certificate.id).where(Certificate.id.in_(wanted), certificate_filter('read:certificates'))
    ).scalars()) if wanted else set()
    for data in dicts:
        if data.get('related_certificate_id') is not None and data['related_certificate_id'] not in readable:
            data['related_certificate_id'] = None
    return dicts


def with_readable_related(row, data):
    """``data`` (``row`` serialized) with its related certificate named only when readable."""
    return hide_unreadable_related([row], [data])[0]


def certificate_for(cert_id, perm, not_found='Certificate not found'):
    """The certificate a route holding ``perm`` acts on; held on every CA, found as before the scope."""
    from models import Certificate, db
    if scope_of(perm) is ALL:
        cert = (db.session.get(Certificate, cert_id)
                if isinstance(cert_id, int) and not isinstance(cert_id, bool) else None)
        if cert is None:
            raise OutOfScope(404, not_found)
        return cert
    try:
        return readable_certificate(cert_id, perm)
    except OutOfScope as refused:
        if refused.status == 404 and not_found != refused.message:
            raise OutOfScope(404, not_found) from None
        raise


def ca_for(ca, perm):
    """The CA ``ca`` (a row, or None when absent) a route holding ``perm`` acts on; held on every
    CA, found as before the scope."""
    if ca is None:
        raise OutOfScope(404, 'CA not found')
    if scope_of(perm) is ALL:
        return ca
    return usable_ca(ca.id, perm)


def _current_username():
    user = getattr(g, 'current_user', None) if has_request_context() else None
    return getattr(user, 'username', None)


def request_in_scope(row, perm) -> bool:
    """Whether ``perm`` reaches a signing request: by its CA once signed; still pending, it has
    no CA, so a limited holder reaches only the requests it created."""
    scope = scope_of(perm)
    if scope is ALL:
        return True
    if not scope:
        return False
    if not row.crt:
        username = _current_username()
        return username is not None and row.created_by == username
    return _covers(scope, _ca_id_of(row))


def readable_request(csr_id, perm='read:csrs', not_found='CSR not found'):
    """The request ``csr_id`` when the caller may read it and ``perm`` reaches it; held on every
    CA, ``perm`` finds it as before the scope."""
    from models import Certificate, db
    row = db.session.get(Certificate, csr_id) if isinstance(csr_id, int) and not isinstance(csr_id, bool) else None
    if row is None:
        raise OutOfScope(404, not_found)
    if scope_of(perm) is ALL:
        return row
    if not request_in_scope(row, 'read:csrs'):
        raise OutOfScope(404, not_found)
    if perm != 'read:csrs' and not request_in_scope(row, perm):
        raise OutOfScope(403, NOT_IN_SCOPE)
    return row
