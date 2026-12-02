"""Permissions limited to some CAs (#464): what a route declared ``ca_scoped`` filters by.

Contract for the routes (lots B1, B2) and the interface (lot C)
--------------------------------------------------------------
* ``require_auth([...], ca_scoped=True)`` lets a permission held on some CAs only pass; any other
  route refuses such a holder (403), so a route not adapted never leaks.
* ``g.permissions`` holds the permissions held on EVERY CA, never a limited one.
  ``g.ca_scope`` is ``{permission: frozenset(CA ids)}`` for the limited ones, empty on a route
  not declared ``ca_scoped`` and for an administrator.
* ``scope_of(perm)`` -> ``ALL`` (held on every CA) or a ``frozenset`` of CA ids (empty: not held).
* ``certificate_filter(perm)`` -> SQL condition on ``Certificate``: its ``caref`` names a CA of
  the scope. A NULL or orphan ``caref`` passes only for ``ALL`` (certificates without a CA of UCM
  are for global holders only).
* ``ca_filter(perm)`` -> SQL condition on ``CA``.
* ``readable_certificate(cert_id, perm='read:certificates')`` -> the ``Certificate``; raises
  ``OutOfScope`` 404 ``Certificate not found`` when absent or outside the ``read:certificates``
  scope, 403 ``Insufficient permissions for this CA`` when readable but ``perm`` does not cover
  its CA.
* ``usable_ca(ca_id, perm)`` -> the ``CA``; raises ``OutOfScope`` 404 ``CA not found`` when absent
  or outside the ``read:cas`` scope, 403 ``Insufficient permissions for this CA`` when readable
  but ``perm`` does not cover it.
* ``OutOfScope`` is answered by the application as an RFC 9457 problem with its status and
  message (same body as the route's own not-found).
* ``scope_condition(scope)`` -> the condition of ``certificate_filter`` for a scope value
  (``ALL`` or a set of CA ids), as ``utils/cert_status`` takes it in its ``scope=`` argument.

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


def _covers(scope, ca_id) -> bool:
    return scope is ALL or (ca_id is not None and ca_id in scope)


def certificate_filter(perm):
    """Condition on Certificate: its CA is in the scope of ``perm``."""
    return scope_condition(scope_of(perm))


def scope_condition(scope):
    """Condition on Certificate for a scope value: ``ALL``, or a set of CA ids its ``caref`` names."""
    from models import CA, Certificate
    if scope is not ALL and not isinstance(scope, (set, frozenset)):
        raise TypeError('scope must be ALL or a set of CA ids, as scope_of(permission) returns it')
    if scope is ALL:
        return true()
    if not scope:
        return false()
    return Certificate.caref.in_(select(CA.refid).where(CA.id.in_(sorted(scope))))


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
    """The CA ``ca_id`` when the caller may read it and ``perm`` covers it."""
    from models import CA, db
    ca = db.session.get(CA, ca_id) if isinstance(ca_id, int) and not isinstance(ca_id, bool) else None
    if ca is None or not _covers(scope_of('read:cas'), ca.id):
        raise OutOfScope(404, 'CA not found')
    if perm != 'read:cas' and not _covers(scope_of(perm), ca.id):
        raise OutOfScope(403, NOT_IN_SCOPE)
    return ca
