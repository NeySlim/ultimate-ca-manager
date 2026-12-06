"""validation_type of the certificates a node older than 3.7 writes during an HA rolling update
(#477): the elected node's task reads the rows above the id step 187 noted, once no such node
beats, each row once. Runs on SQLite and, through scripts/ci/pg-app-tests.txt, on PostgreSQL."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from models import Certificate, db
from models.system_config import SystemConfig
from services import validation_type_catch_up as catch_up
from tests.cluster_clock_support import freeze_cluster_clock
from tests.test_certificates_validation_type import DV, EV, _pem

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def noted(app):
    """Step 187's cursor at the current highest id; removed afterwards."""
    with app.app_context():
        top = db.session.query(db.func.max(Certificate.id)).scalar() or 0
        SystemConfig.query.filter_by(key=catch_up.CURSOR_KEY).delete()
        db.session.add(SystemConfig(key=catch_up.CURSOR_KEY, value=str(top)))
        db.session.commit()
    yield top
    with app.app_context():
        SystemConfig.query.filter_by(key=catch_up.CURSOR_KEY).delete()
        db.session.commit()


@pytest.fixture
def older_node(app, monkeypatch):
    """HA, this node 'vt-a', a 3.6 node beating; yields a function that stops it."""
    from config.settings import Config
    from models.cluster import ClusterNode
    from services.scheduler_leader import cluster_utc_now
    monkeypatch.setattr(Config, 'HA_MODE', True)
    monkeypatch.setattr(Config, 'NODE_ID', 'vt-a')
    freeze_cluster_clock(monkeypatch)
    name = f'vt-b-{uuid.uuid4().hex[:6]}'
    with app.app_context():
        now = cluster_utc_now()
        db.session.add(ClusterNode(node_id=name, started_at=now - timedelta(minutes=10),
                                   heartbeat_at=now, is_leader=False, pid=1, version='3.6'))
        db.session.commit()

    def stops():
        with app.app_context():
            db.session.get(ClusterNode, name).pid = None
            db.session.commit()
    yield stops
    with app.app_context():
        ClusterNode.query.filter_by(node_id=name).delete(synchronize_session=False)
        db.session.commit()


def _written_by_an_older_node(app, cn, oids=()):
    """A row as 3.6 stores it: the crt, no validation_type."""
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr=cn, subject=f'CN={cn}', subject_cn=cn,
                          crt=_pem(cn, oids), source='manual')
        db.session.add(row)
        db.session.commit()
        db.session.execute(text('UPDATE certificates SET validation_type = NULL WHERE id = :i'), {'i': row.id})
        db.session.commit()
        return row.id


def _types(app, ids):
    with app.app_context():
        db.session.expire_all()
        return [db.session.get(Certificate, i).validation_type for i in ids]


def _cursor(app):
    with app.app_context():
        db.session.expire_all()
        return SystemConfig.query.filter_by(key=catch_up.CURSOR_KEY).one().value


def test_the_rows_of_a_3_6_node_get_their_type_once_it_is_gone(app, noted, older_node, monkeypatch):
    monkeypatch.setattr(catch_up, 'BATCH', 2)  # several batches
    ids = [_written_by_an_older_node(app, f'vt-old-{n}.test', oids)
           for n, oids in enumerate([(EV,), (), (DV,), ('1.2.3.4',)])]
    with app.app_context():
        assert catch_up.scheduled_catch_up() == 0
    assert _types(app, ids) == [None] * 4
    older_node()
    with app.app_context():
        assert catch_up.scheduled_catch_up() == 2  # the next pass, without a restart
    assert _types(app, ids) == ['ev', None, 'dv', None]
    assert _cursor(app) == catch_up.DONE


def test_the_rows_up_to_the_noted_id_are_not_read_again(app, monkeypatch):
    """Step 187 read them: a row it left NULL is never parsed by the task."""
    before = _written_by_an_older_node(app, 'vt-before.test', (EV,))
    after = _written_by_an_older_node(app, 'vt-after.test', (EV,))
    with app.app_context():
        SystemConfig.query.filter_by(key=catch_up.CURSOR_KEY).delete()
        db.session.add(SystemConfig(key=catch_up.CURSOR_KEY, value=str(before)))
        db.session.commit()
    read = []
    original = catch_up._type_of
    monkeypatch.setattr(catch_up, '_type_of', lambda crt: read.append(crt) or original(crt))
    try:
        with app.app_context():
            assert catch_up.scheduled_catch_up() == 1
        assert _types(app, [before, after]) == [None, 'ev']
        assert len(read) == 1
    finally:
        with app.app_context():
            SystemConfig.query.filter_by(key=catch_up.CURSOR_KEY).delete()
            db.session.commit()


def test_done_reads_nothing_again(app, noted, monkeypatch):
    _written_by_an_older_node(app, 'vt-plain.test')
    with app.app_context():
        assert catch_up.scheduled_catch_up() == 0
    assert _cursor(app) == catch_up.DONE
    late = _written_by_an_older_node(app, 'vt-late.test', (EV,))
    monkeypatch.setattr(catch_up, '_type_of', lambda crt: pytest.fail('read after done'))
    with app.app_context():
        assert catch_up.scheduled_catch_up() == 0
    assert _types(app, [late]) == [None]


def test_without_a_noted_id_the_task_reads_nothing(app, monkeypatch):
    """A database created at 3.7 or later: every write recorded the type."""
    with app.app_context():
        assert SystemConfig.query.filter_by(key=catch_up.CURSOR_KEY).first() is None
    _written_by_an_older_node(app, 'vt-fresh.test', (EV,))
    monkeypatch.setattr(catch_up, '_type_of', lambda crt: pytest.fail('read without a cursor'))
    with app.app_context():
        assert catch_up.scheduled_catch_up() == 0


def test_a_row_rewritten_meanwhile_keeps_its_own_type(app, noted, monkeypatch):
    cert_id = _written_by_an_older_node(app, 'vt-race.test', (EV,))
    original = catch_up._type_of

    def racing(crt):
        kind = original(crt)
        db.session.execute(text('UPDATE certificates SET crt = :c WHERE id = :i'),
                           {'c': _pem('vt-race.test', (DV,)), 'i': cert_id})
        return kind
    monkeypatch.setattr(catch_up, '_type_of', racing)
    with app.app_context():
        assert catch_up.scheduled_catch_up() == 0
    assert _types(app, [cert_id]) == [None]


def test_the_scheduler_runs_the_task(app, noted):
    cert_id = _written_by_an_older_node(app, 'vt-task.test', (EV,))
    with app.app_context():
        assert app.scheduler.run_task_now('validation_type_catch_up')['last_status'] == 'ok'
    assert _types(app, [cert_id]) == ['ev']
