"""A job is cancelled with its type's own permission: also_readable_by (write:backups on a
backup) reads the job and never stops it, on the normal route and on the held-database one."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from auth.unified import AuthManager
from config.settings import Config
from models import User, db
from services import jobs
from services.jobs import backup as backup_job
from services.jobs import runner, store
from utils.datetime_utils import utc_now

T = store.T
BACKUP_PASSWORD = 'Route-Backup-Password-42'


@pytest.fixture
def backup_job_id(app, auth_client, tmp_path, monkeypatch):
    monkeypatch.setattr(Config, 'BACKUP_DIR', tmp_path, raising=False)
    monkeypatch.setattr(Config, 'HA_MODE', False, raising=False)
    # Never dispatched: the job stays pending, so a cancellation has something to stop
    monkeypatch.setattr(runner, 'dispatch_job', lambda job_id: None)
    with app.app_context():
        before = {x[0] for x in db.session.execute(select(T.c.id).where(T.c.kind == backup_job.KIND))}
        db.session.rollback()
    r = auth_client.post('/api/v2/system/backup', json={'password': BACKUP_PASSWORD},
                         headers={'Prefer': 'respond-async'})
    assert r.status_code in (200, 202), r.data
    with app.app_context():
        ids = [x[0] for x in db.session.execute(select(T.c.id).where(T.c.kind == backup_job.KIND))
               if x[0] not in before]
        db.session.rollback()
    assert len(ids) == 1
    job_id = ids[0]
    yield job_id
    with app.app_context():
        store.cancel_or_flag(db.session, job_id, jobs._now())
        db.session.execute(T.delete().where(T.c.id == job_id))
        db.session.commit()
        db.session.remove()


def _key(app, perms):
    with app.app_context():
        user = User(username=f'cp-{uuid.uuid4().hex[:8]}', role='admin',
                    email=f'{uuid.uuid4().hex[:8]}@example.test')
        user.set_password('TestPass123!')
        db.session.add(user)
        db.session.commit()
        made = AuthManager().create_api_key(user.id, f'k-{uuid.uuid4().hex[:6]}', perms,
                                            not_after=utc_now() + timedelta(hours=1))
        db.session.remove()
    return {'X-API-Key': made['key']}


def test_write_backups_reads_a_backup_job_but_cannot_cancel_it(app, backup_job_id):
    headers = _key(app, ['write:backups'])
    c = app.test_client()
    assert c.get(f'/api/v2/system/jobs/{backup_job_id}', headers=headers).status_code == 200
    assert c.post(f'/api/v2/system/jobs/{backup_job_id}/cancel', headers=headers).status_code == 403
    with app.app_context():
        row = jobs.get_job(backup_job_id)
        assert row['state'] not in jobs.FINAL_STATES
        db.session.rollback()


def test_admin_system_cancels_a_backup_job(app, backup_job_id):
    headers = _key(app, ['admin:system'])
    r = app.test_client().post(f'/api/v2/system/jobs/{backup_job_id}/cancel', headers=headers)
    assert r.status_code == 200, r.data


def test_the_held_database_route_applies_the_same_rule(app, monkeypatch):
    from api.v2.system import jobs as routes
    from flask import g
    monkeypatch.setattr(routes, '_held_job', lambda job_id, view: ({'kind': backup_job.KIND}, None))
    with app.test_request_context():
        g.permissions = ['write:backups']
        resp = routes.held_cancel('x', {})
    assert resp[1] == 403
