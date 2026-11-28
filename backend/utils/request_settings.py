"""The settings every request reads (HSTS, session limits, public hosts): one ``IN`` query at
their first read in a request, kept on ``g`` until its teardown (app.py). Outside a request,
or for any other key, each read goes to the database. Nothing outlives the request.
"""
from itertools import chain

from flask import g, has_request_context
from sqlalchemy import event
from sqlalchemy.orm import Session

FIXED_KEYS = (
    'hsts_enabled', 'hsts_include_subdomains', 'hsts_max_age',
    'session_timeout', 'session_max_lifetime',
    'base_url', 'protocol_base_url', 'acme_public_vhost', 'acme_public_port',
)
_ATTR = '_ucm_fixed_settings'
_TABLE = 'system_config'


def setting_value(key):
    """The stored value of ``key``, None when it has no row; raises when the database cannot
    answer, so each reader keeps its own fallback. Nothing is kept from a failed read."""
    from models import SystemConfig
    if key not in FIXED_KEYS or not has_request_context():
        row = SystemConfig.query.filter_by(key=key).first()
        return row.value if row else None
    memo = g.get(_ATTR)
    if memo is None:
        memo = {row.key: row.value
                for row in SystemConfig.query.filter(SystemConfig.key.in_(FIXED_KEYS)).all()}
        setattr(g, _ATTR, memo)
    return memo.get(key)


def forget():
    """The next read of this request goes to the database again."""
    if has_request_context():
        g.pop(_ATTR, None)


def _writes_settings(statement):
    table = getattr(statement, 'table', None)
    return getattr(table, 'name', None) == _TABLE


def _after_flush(session, _context):
    from models import SystemConfig
    if any(isinstance(obj, SystemConfig)
           for obj in chain(session.new, session.dirty, session.deleted)):
        forget()


def _do_orm_execute(state):
    if (state.is_insert or state.is_update or state.is_delete) and _writes_settings(state.statement):
        forget()


def _after_soft_rollback(_session, _previous):
    forget()


# A request that writes a setting, or rolls back, reads the database again afterwards
for _name, _fn in (('after_flush', _after_flush), ('do_orm_execute', _do_orm_execute),
                   ('after_soft_rollback', _after_soft_rollback)):
    if not event.contains(Session, _name, _fn):
        event.listen(Session, _name, _fn)
