"""One decision per approval request, whatever another connection decides at the same moment.

SQLite (WAL, one connection per thread) and PostgreSQL (UCM_TEST_APP_PG_URL) alike.
"""
import contextlib
import sqlite3
import threading

import pytest
from sqlalchemy import create_engine

from models import Certificate, db
from models.policy import ApprovalRequest
from tests.test_approval_fail_closed import _approval_policy, _cleanup, _json, _operator_client


@contextlib.contextmanager
def _two_connections(app, path, timeout=30):
    """SQLite: the session database copied to a file opened with one connection per thread
    (the in-memory one is a single shared connection); PostgreSQL already does so."""
    with app.app_context():
        memory = db.engine
        if memory.dialect.name != 'sqlite':
            db.session.remove()
            yield
            return
        db.session.commit()
        db.session.remove()
        raw = memory.raw_connection()
        target = sqlite3.connect(path)
        raw.driver_connection.backup(target)
        target.execute('PRAGMA journal_mode=WAL')
        target.close()
        raw.close()
        engines = db._app_engines[app]
        engines[None] = create_engine(f'sqlite:///{path}', connect_args={'timeout': timeout})
    try:
        yield
    finally:
        with app.app_context():
            db.session.remove()
            engines[None].dispose()
            engines[None] = memory


@pytest.mark.parametrize('first, second', [('approve', 'reject'), ('reject', 'approve')])
def test_two_opposite_decisions_at_once_leave_one(
        app, auth_client, create_ca, create_user, monkeypatch, tmp_path, first, second):
    """The second one is sent while the first has read the request and written nothing yet."""
    from api.v2 import policies
    cn = f'race-{first}.example.test'
    ca = create_ca(cn=f'Race {first} CA')
    policy_id = _approval_policy(app, ca['id'], name=f'race-{first}')
    queued = _json(_operator_client(app, create_user), 'post', '/api/v2/certificates',
                   {'cn': cn, 'ca_id': ca['id'], 'validity_days': 30})
    approval_id = queued.get_json()['data']['approval_id']
    answers, racer = {}, []

    def decide(name):
        answers[name] = _json(auth_client, 'post', f'/api/v2/approvals/{approval_id}/{name}',
                              {'comment': name}).status_code
    real = policies._user_can_act_on_approval

    def race(user, approval):
        if not racer:
            racer.append(threading.Thread(target=decide, args=(second,)))
            racer[0].start()
            racer[0].join(2)  # done before the first one writes, unless the first holds the request
        return real(user, approval)
    monkeypatch.setattr(policies, '_user_can_act_on_approval', race)
    try:
        with _two_connections(app, tmp_path / 'decided.db'):
            decide(first)
            racer[0].join(60)
            with app.app_context():
                status = db.session.get(ApprovalRequest, approval_id).status
                issued = Certificate.query.filter(Certificate.subject.contains(f'CN={cn}')).count()
        assert answers == {first: 200, second: 400}
        assert (status, issued) == {'approve': ('approved', 1), 'reject': ('rejected', 0)}[first]
    finally:
        _cleanup(app, policy_id, cn)
