"""Deleting a CA with the sub-CAs and certificates below it (#490): all or nothing, leaves first.

The plain DELETE keeps refusing a CA with sub-CAs or certificates; the tree route deletes the
whole once its name is typed, refuses while a binding names a CA of the tree or the caller's
delete:certificates misses one, and leaves everything whole when anything fails.
"""
import uuid

import pytest

from models import CA, Certificate, db
from models.audit_log import AuditLog
from models.scep import ScepProfile
from services.ca_service import CAService
from tests.ca_scope_support import World

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CAS = '/api/v2/cas'


def _intermediate(client, parent_id, cn):
    r = client.post(CAS, json={
        'type': 'intermediate', 'parentCAId': parent_id, 'commonName': cn, 'organization': 'Test Org',
        'country': 'US', 'keyAlgo': 'RSA', 'keySize': 2048, 'validityYears': 5, 'hashAlgorithm': 'sha256'})
    assert r.status_code in (200, 201), r.data
    return r.get_json()['data']


@pytest.fixture
def tree(app, auth_client, create_ca, create_cert):
    """Root > sub > leaf CA, a valid certificate under each, two under the root."""
    tag = uuid.uuid4().hex[:6]
    root = create_ca(cn=f'Tree490 Root {tag}')
    sub = _intermediate(auth_client, root['id'], f'Tree490 Sub {tag}')
    leaf = _intermediate(auth_client, sub['id'], f'Tree490 Leaf {tag}')
    certs = [create_cert(cn=f'r1-{tag}.example.test', ca_id=root['id'])['id'],
             create_cert(cn=f'r2-{tag}.example.test', ca_id=root['id'])['id'],
             create_cert(cn=f's-{tag}.example.test', ca_id=sub['id'])['id'],
             create_cert(cn=f'l-{tag}.example.test', ca_id=leaf['id'])['id']]
    with app.app_context():
        name = db.session.get(CA, root['id']).descr
    return {'root': root['id'], 'sub': sub['id'], 'leaf': leaf['id'], 'certs': certs, 'name': name}


def _present(app, tree):
    with app.app_context():
        cas = [i for i in (tree['root'], tree['sub'], tree['leaf']) if db.session.get(CA, i) is not None]
        certs = [i for i in tree['certs'] if db.session.get(Certificate, i) is not None]
    return cas, certs


def _files(app, tree):
    from utils.file_naming import ca_cert_path, ca_key_path, cert_cert_path
    with app.app_context():
        paths = []
        for i in (tree['root'], tree['sub'], tree['leaf']):
            ca = db.session.get(CA, i)
            paths += [ca_cert_path(ca), ca_key_path(ca)]
        paths += [cert_cert_path(db.session.get(Certificate, i)) for i in tree['certs']]
    return [p for p in paths if p.exists()]


def _top_audit(app):
    with app.app_context():
        return db.session.query(db.func.max(AuditLog.id)).scalar() or 0


def _audit_since(app, top):
    with app.app_context():
        return [(r.action, r.resource_id, r.username, r.success)
                for r in AuditLog.query.filter(AuditLog.id > top).order_by(AuditLog.id)]


def test_the_plain_delete_still_refuses_a_ca_that_issued(auth_client, tree):
    r = auth_client.delete(f"{CAS}/{tree['root']}")
    assert r.status_code == 409, r.data
    assert 'intermediate CA(s) depend on it' in r.get_json()['message']


def test_the_preview_counts_the_tree_and_changes_nothing(app, auth_client, tree):
    r = auth_client.get(f"{CAS}/{tree['root']}/delete-tree")
    assert r.status_code == 200, r.data
    data = r.get_json()['data']
    assert (data['name'], data['cas'], data['sub_cas'], data['certificates']) == (tree['name'], 3, 2, 4)
    assert data['blockers'] == [] and data['can_delete'] is True
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    # A sub-CA's own tree is what lies below it only
    sub = auth_client.get(f"{CAS}/{tree['sub']}/delete-tree").get_json()['data']
    assert (sub['cas'], sub['sub_cas'], sub['certificates']) == (2, 1, 2)


@pytest.mark.parametrize('confirm', [None, '', 'wrong name', 42])
def test_a_name_that_does_not_match_deletes_nothing(app, auth_client, tree, confirm):
    body = {} if confirm is None else {'confirm': confirm}
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json=body)
    assert r.status_code == 400, r.data
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])


def test_the_tree_goes_leaves_first_with_one_audit_entry_each(app, auth_client, tree):
    files = _files(app, tree)
    assert len(files) >= 7  # three certificates and keys of CAs, four certificates
    top = _top_audit(app)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted'] == {'cas': 3, 'sub_cas': 2, 'certificates': 4, 'mtls_enrolments': 0,
                                                 'revoked': 0}
    assert _present(app, tree) == ([], [])
    assert [p for p in files if p.exists()] == []

    entries = _audit_since(app, top)
    deleted_cas = [rid for action, rid, _, ok in entries if action == 'ca_deleted' and ok]
    deleted_certs = {int(rid) for action, rid, _, ok in entries if action == 'cert_deleted' and ok}
    assert deleted_cas == [str(tree['leaf']), str(tree['sub']), str(tree['root'])]
    assert deleted_certs == set(tree['certs'])
    summary = [e for e in entries if e[0] == 'ca_tree_deleted']
    assert summary == [('ca_tree_deleted', str(tree['root']), 'admin', True)]
    assert all(user == 'admin' for action, _, user, _ in entries if action in ('ca_deleted', 'cert_deleted'))


def test_a_scep_profile_on_a_sub_ca_refuses_the_whole_and_is_named(app, auth_client, tree):
    with app.app_context():
        leaf = db.session.get(CA, tree['leaf'])
        profile = ScepProfile(name=f'tree490-{uuid.uuid4().hex[:6]}', url_slug=f't490-{uuid.uuid4().hex[:6]}',
                              ca_refid=leaf.refid, auto_approve=True)
        db.session.add(profile)
        db.session.commit()
        profile_id, profile_name, leaf_name = profile.id, profile.name, leaf.descr
    try:
        preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
        assert preview['can_delete'] is False
        r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 409, r.data
        blockers = r.get_json()['details']['blockers']
        assert blockers == preview['blockers']
        assert [(b['ca_id'], b['ca_name'], b['reason'], b['names']) for b in blockers] == [
            (tree['leaf'], leaf_name, 'binding', [profile_name])]
        assert 'SCEP profile' in blockers[0]['message']
        assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    finally:
        with app.app_context():
            db.session.delete(db.session.get(ScepProfile, profile_id))
            db.session.commit()


def test_a_failure_midway_leaves_everything_whole(app, auth_client, tree, monkeypatch):
    files = _files(app, tree)
    original = CAService.stage_ca_deletion

    def stage(ca, username, *rest):
        if ca.id == tree['root']:  # the certificates and both sub-CAs are staged by now
            raise RuntimeError('refused by the database')
        return original(ca, username, *rest)
    monkeypatch.setattr(CAService, 'stage_ca_deletion', staticmethod(stage))
    top = _top_audit(app)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 500, r.data
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    assert [p for p in files if p.exists()] == files
    entries = _audit_since(app, top)
    assert [e for e in entries if e[0] in ('ca_deleted', 'cert_deleted')] == []
    assert [e for e in entries if e[0] == 'ca_tree_deleted'] == [
        ('ca_tree_deleted', str(tree['root']), 'admin', False)]


def _scoped_client(app, permissions, scoped=(), ca_ids=()):
    world = World(app)
    user = world.user(custom_role=world.role(permissions=permissions, scoped=scoped, ca_ids=ca_ids))
    return world, world.login(user)[0]


def test_delete_certificates_must_cover_every_ca_of_the_tree(app, tree):
    world, client = _scoped_client(app, ['delete:cas', 'read:cas'], scoped=['delete:certificates'],
                                   ca_ids=[tree['root'], tree['sub']])
    try:
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 409, r.data
        assert [(b['ca_id'], b['reason']) for b in r.get_json()['details']['blockers']] == [
            (tree['leaf'], 'out_of_scope')]
        assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
        # The sub-CA's own tree holds the leaf too
        with app.app_context():
            sub_name = db.session.get(CA, tree['sub']).descr
        assert client.post(f"{CAS}/{tree['sub']}/delete-tree", json={'confirm': sub_name}).status_code == 409
    finally:
        world.clean()


def test_a_covering_scope_deletes_the_tree(app, tree):
    world, client = _scoped_client(app, ['delete:cas'], scoped=['delete:certificates'],
                                   ca_ids=[tree['root'], tree['sub'], tree['leaf']])
    try:
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 200, r.data
        assert _present(app, tree) == ([], [])
    finally:
        world.clean()


@pytest.mark.parametrize('permissions', [['delete:cas'], ['delete:certificates']])
def test_both_permissions_are_needed(app, tree, permissions):
    world, client = _scoped_client(app, permissions)
    try:
        assert client.get(f"{CAS}/{tree['root']}/delete-tree").status_code == 403
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 403, r.data
        assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    finally:
        world.clean()


def test_a_ca_without_anything_below_goes_alone(app, auth_client, create_ca):
    ca = create_ca(cn=f'Tree490 Alone {uuid.uuid4().hex[:6]}')
    with app.app_context():
        name = db.session.get(CA, ca['id']).descr
    r = auth_client.post(f"{CAS}/{ca['id']}/delete-tree", json={'confirm': name})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted'] == {'cas': 1, 'sub_cas': 0, 'certificates': 0, 'mtls_enrolments': 0, 'revoked': 0}


def test_an_unknown_ca_is_404(auth_client):
    assert auth_client.get(f'{CAS}/987654/delete-tree').status_code == 404
    assert auth_client.post(f'{CAS}/987654/delete-tree', json={'confirm': 'x'}).status_code == 404


def test_a_sub_ca_that_appeared_under_the_tree_refuses_the_commit(app, auth_client, tree, monkeypatch):
    """A CA naming a CA of the tree as parent, found just before the commit: 409, nothing deleted."""
    original = CAService.stage_ca_deletion
    newcomer = []

    def stage(ca, username, *rest):
        if ca.id == tree['root'] and not newcomer:
            late = CA(refid=str(uuid.uuid4()), descr='Tree490 latecomer', serial=0, caref=ca.refid,
                      subject='CN=Tree490 latecomer', issuer=ca.subject, crt=ca.crt)
            db.session.add(late)
            db.session.flush()
            newcomer.append(late.refid)
        return original(ca, username, *rest)
    monkeypatch.setattr(CAService, 'stage_ca_deletion', staticmethod(stage))
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 409, r.data
    assert 'Try again' in r.get_json()['message']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    with app.app_context():
        assert CA.query.filter_by(refid=newcomer[0]).first() is None  # rolled back with the rest


def test_a_deadlock_answers_409_and_deletes_nothing(app, auth_client, tree, monkeypatch):
    from sqlalchemy.exc import OperationalError

    class Deadlock(Exception):
        sqlstate = '40P01'

    def stage(ca, username, *rest):
        raise OperationalError('DELETE', {}, Deadlock())
    monkeypatch.setattr(CAService, 'stage_ca_deletion', staticmethod(stage))
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 409, r.data
    assert 'Try again' in r.get_json()['message']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])


def test_a_ca_whose_parent_was_deleted_meanwhile_is_not_written(app):
    """The flush that gives a CA its parent locks the parent's row: a parent read, then deleted by
    another transaction, refuses it; a parent never read (a restore's forward reference) does not."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from sqlalchemy import delete
    from models.ca_parent_lock import ParentGone
    from tests.test_backfill_cross_dupes import _cert, _row
    key = ec.generate_private_key(ec.SECP256R1())
    with app.app_context():
        parent_id = _row(_cert(key, f'Tree490 parent {uuid.uuid4().hex[:6]}'), key)
        parent = db.session.get(CA, parent_id)
        refid = parent.refid
        with db.engine.begin() as other:
            other.execute(delete(CA.__table__).where(CA.__table__.c.id == parent_id))
        db.session.add(CA(refid=str(uuid.uuid4()), descr='Tree490 orphan', serial=0, caref=refid,
                          subject='CN=Tree490 orphan', issuer='CN=gone', crt='placeholder'))
        with pytest.raises(ParentGone):
            db.session.flush()
        db.session.rollback()
        assert CA.query.filter_by(descr='Tree490 orphan').first() is None
        forward = CA(refid=str(uuid.uuid4()), descr='Tree490 forward', serial=0, caref=str(uuid.uuid4()),
                     subject='CN=Tree490 forward', issuer='CN=later', crt='placeholder')
        db.session.add(forward)
        db.session.flush()
        db.session.delete(forward)
        db.session.commit()


@pytest.mark.skipif(__import__('tests.pg_app_harness', fromlist=['ENABLED']).ENABLED,
                    reason='PostgreSQL locks the parent row first: its race is the cascade test below')
def test_a_sub_ca_whose_parent_goes_during_its_creation_answers_409(app, auth_client, create_ca):
    """The parent read by the request, deleted before the sub-CA is written: 409, not 500."""
    from sqlalchemy import delete, event
    from sqlalchemy.orm import Session
    parent = create_ca(cn=f'Tree490 vanishing {uuid.uuid4().hex[:6]}')

    done = []

    def vanish(session, context, instances):
        # Another transaction deletes the parent just before the sub-CA is written
        if not done and any(isinstance(o, CA) and o.caref for o in session.new):
            done.append(True)
            with db.engine.begin() as other:
                other.execute(delete(CA.__table__).where(CA.__table__.c.id == parent['id']))
    event.listen(Session, 'before_flush', vanish)
    try:
        r = auth_client.post(CAS, json={
            'type': 'intermediate', 'parentCAId': parent['id'], 'commonName': f'Tree490 late {uuid.uuid4().hex[:6]}',
            'organization': 'Test Org', 'country': 'US', 'keyAlgo': 'RSA', 'keySize': 2048, 'validityYears': 5,
            'hashAlgorithm': 'sha256'})
    finally:
        if event.contains(Session, 'before_flush', vanish):
            event.remove(Session, 'before_flush', vanish)
    assert r.status_code == 409, r.data
    assert r.get_json()['message'] == 'The parent CA was deleted meanwhile'
    with app.app_context():
        assert CA.query.filter(CA.descr.like('Tree490 late %')).count() == 0


def test_a_tree_past_the_bound_is_refused_in_the_preview_and_the_post(app, auth_client, tree, monkeypatch):
    from services.ca import tree_deletion
    monkeypatch.setattr(tree_deletion, 'MAX_TREE_CERTIFICATES', 3)
    preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
    assert preview['can_delete'] is False
    assert [(b['ca_id'], b['reason']) for b in preview['blockers']] == [(tree['root'], 'too_large')]
    assert 'one by one' in preview['blockers'][0]['message']
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 409, r.data
    assert [b['reason'] for b in r.get_json()['details']['blockers']] == ['too_large']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    # The sub-CA's own tree is within the bound
    with app.app_context():
        sub_name = db.session.get(CA, tree['sub']).descr
    assert auth_client.post(f"{CAS}/{tree['sub']}/delete-tree", json={'confirm': sub_name}).status_code == 200


def test_staging_past_its_time_budget_deletes_nothing(app, auth_client, tree, monkeypatch):
    """A third of the worker timeout: the request answers 409 before the worker is killed."""
    from services.ca import tree_deletion
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(tree_deletion, 'monotonic', lambda: next(clock))
    monkeypatch.setenv('UCM_WORKER_TIMEOUT', '120')
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 409, r.data
    assert 'one by one' in r.get_json()['message']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])


def test_the_budget_also_counts_the_cas_without_certificates(app, auth_client, create_ca, monkeypatch):
    """A tree of CAs that issued nothing is timed too: each CA staged is checked against the budget."""
    from services.ca import tree_deletion
    tag = uuid.uuid4().hex[:6]
    root = create_ca(cn=f'Tree490 Bare {tag}')
    sub = _intermediate(auth_client, root['id'], f'Tree490 Bare sub {tag}')
    with app.app_context():
        name = db.session.get(CA, root['id']).descr
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(tree_deletion, 'monotonic', lambda: next(clock))
    monkeypatch.setenv('UCM_WORKER_TIMEOUT', '120')
    r = auth_client.post(f"{CAS}/{root['id']}/delete-tree", json={'confirm': name})
    assert r.status_code == 409, r.data
    with app.app_context():
        assert db.session.get(CA, root['id']) is not None and db.session.get(CA, sub['id']) is not None


def test_the_enrolments_are_looked_for_once_for_the_whole_tree(auth_client, tree, monkeypatch):
    import services.mtls_enrollment as enrolment_service
    calls = []
    original = enrolment_service.enrolments_by_issuer

    def counted(cas):
        calls.append(len(cas))
        return original(cas)
    monkeypatch.setattr(enrolment_service, 'enrolments_by_issuer', counted)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert calls == [3]


@pytest.fixture
def scep_on_leaf(app, tree):
    with app.app_context():
        leaf = db.session.get(CA, tree['leaf'])
        profile = ScepProfile(name=f'tree490-{uuid.uuid4().hex[:6]}', url_slug=f't490-{uuid.uuid4().hex[:6]}',
                              ca_refid=leaf.refid, auto_approve=True)
        db.session.add(profile)
        db.session.commit()
        profile_id, name = profile.id, profile.name
    yield name
    with app.app_context():
        db.session.delete(db.session.get(ScepProfile, profile_id))
        db.session.commit()


@pytest.mark.parametrize('reads_scep', [True, False])
def test_bindings_are_named_only_to_a_reader_of_their_kind(app, tree, scep_on_leaf, reads_scep):
    permissions = ['delete:cas', 'delete:certificates', 'read:cas'] + (['read:scep'] if reads_scep else [])
    world, client = _scoped_client(app, permissions)
    try:
        [blocker] = client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']['blockers']
        assert blocker['count'] == 1
        assert blocker['names'] == ([scep_on_leaf] if reads_scep else [])
    finally:
        world.clean()


@pytest.mark.parametrize('reads_est', [True, False])
def test_an_est_label_is_named_only_to_a_reader_of_est(app, create_ca, reads_est):
    import json as _json
    from models import SystemConfig
    ca = create_ca(cn=f'Tree490 EST {uuid.uuid4().hex[:6]}')
    label = f'secret-label-{uuid.uuid4().hex[:6]}'
    with app.app_context():
        refid = db.session.get(CA, ca['id']).refid
        row = SystemConfig.query.filter_by(key='est_labels').first()
        saved = row.value if row else None
        if row is None:
            row = SystemConfig(key='est_labels')
            db.session.add(row)
        row.value = _json.dumps({label: refid})
        db.session.commit()
    world, client = _scoped_client(app, ['delete:cas', 'read:cas'] + (['read:est'] if reads_est else []))
    try:
        r = client.delete(f"{CAS}/{ca['id']}")
        assert r.status_code == 409, r.data
        message = r.get_json()['message']
        assert 'EST label' in message
        assert (label in message) is reads_est
    finally:
        world.clean()
        with app.app_context():
            row = SystemConfig.query.filter_by(key='est_labels').first()
            if saved is None:
                db.session.delete(row)
            else:
                row.value = saved
            db.session.commit()


def test_a_certificate_that_fails_to_stage_leaves_everything_whole(app, auth_client, tree, monkeypatch):
    """strict=True: a step a single deletion only logs (a link not cleared) rolls the tree back."""
    import services.cert.related_pair as related_pair
    original = related_pair.unlink_rows_naming

    def unlink(cert_id, *args, **kwargs):
        if cert_id == tree['certs'][0]:  # a root certificate, staged last
            raise RuntimeError('refused by the database')
        return original(cert_id, *args, **kwargs)
    monkeypatch.setattr(related_pair, 'unlink_rows_naming', unlink)
    files = _files(app, tree)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 500, r.data
    assert 'nothing was deleted' in r.get_json()['message']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    assert [p for p in files if p.exists()] == files


@pytest.mark.skipif(not __import__('tests.pg_app_harness', fromlist=['ENABLED']).ENABLED,
                    reason='row locks of PostgreSQL: the application suite on PostgreSQL only')
def test_a_sub_ca_created_during_the_cascade_is_never_left_orphan(app, auth_client, tree, monkeypatch):
    """A sub-CA asked for under the root while the cascade holds the tree: it waits for the commit
    and is refused, or it committed first and the cascade answers 409; never a CA without parent."""
    import threading
    import time
    from tests.conftest import clear_admin_password_flag
    original = CAService.stage_ca_deletion
    staging, go = threading.Event(), threading.Event()

    def stage(ca, username, *rest):
        if ca.id == tree['root']:
            staging.set()
            go.wait(20)
        return original(ca, username, *rest)
    monkeypatch.setattr(CAService, 'stage_ca_deletion', staticmethod(stage))
    clear_admin_password_flag(app)
    creator = app.test_client()
    assert creator.post('/api/v2/auth/login/password', json={'username': 'admin', 'password': 'changeme123'}).status_code == 200
    with app.app_context():
        root_refid = db.session.get(CA, tree['root']).refid
    answers = {}

    def cascade():
        answers['cascade'] = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']}).status_code

    def create():
        answers['create'] = creator.post(CAS, json={
            'type': 'intermediate', 'parentCAId': tree['root'], 'commonName': f'Tree490 racer {uuid.uuid4().hex[:6]}',
            'organization': 'Test Org', 'country': 'US', 'keyAlgo': 'RSA', 'keySize': 2048, 'validityYears': 5,
            'hashAlgorithm': 'sha256'}).status_code

    def link():
        # A CA given the root as parent through the ORM alone, as an import links one
        from models.ca_parent_lock import ParentGone
        with app.app_context():
            parent = db.session.get(CA, tree['root'])
            db.session.add(CA(refid=str(uuid.uuid4()), descr='Tree490 linked', serial=0, caref=parent.refid,
                              subject='CN=Tree490 linked', issuer=parent.subject, crt=parent.crt))
            try:
                db.session.commit()
                answers['link'] = 'committed'
            except ParentGone:
                db.session.rollback()
                answers['link'] = 'refused'
    first = threading.Thread(target=cascade)
    first.start()
    assert staging.wait(20)
    racers = [threading.Thread(target=create), threading.Thread(target=link)]
    for racer in racers:
        racer.start()
    time.sleep(1.5)  # both reach their flush and wait on the root's row
    go.set()
    first.join(60)
    for racer in racers:
        racer.join(60)
    second = racers[0]
    assert not first.is_alive() and not any(racer.is_alive() for racer in racers)
    with app.app_context():
        root_left = db.session.get(CA, tree['root']) is not None
        children = CA.query.filter_by(caref=root_refid).all()
        assert all(root_left for _ in children), 'a sub-CA was left without its parent'
    assert (answers['cascade'], root_left) in ((200, False), (409, True)), answers
    if answers['cascade'] == 200:
        assert answers['create'] == 409 and answers['link'] == 'refused', answers
    with app.app_context():
        CA.query.filter_by(descr='Tree490 linked').delete()
        db.session.commit()


@pytest.fixture
def cabf_sub(app, tree):
    """The tree's sub-CA in CA/Browser Forum mode: its one certificate is still valid."""
    with app.app_context():
        db.session.get(CA, tree['sub']).cabf_mode = True
        db.session.commit()
    return tree


def _revoked(app, cert_id):
    with app.app_context():
        row = db.session.get(Certificate, cert_id)
        return None if row is None else (bool(row.revoked), row.revoke_reason)


@pytest.mark.parametrize('reason', [None, 'superseded'], ids=['default', 'chosen'])
def test_the_cascade_revokes_what_a_cabf_ca_issued_before_deleting_it(app, auth_client, cabf_sub, reason):
    tree = cabf_sub
    preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
    assert preview['cabf_to_revoke'] == 1
    top = _top_audit(app)
    body = {'confirm': tree['name']} if reason is None else {'confirm': tree['name'], 'revocation_reason': reason}
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json=body)
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['revoked'] == 1
    assert _present(app, tree) == ([], [])
    audit = _audit_since(app, top)
    revoked = [a for a in audit if a[0] == 'cert_revoked']
    assert [a[1] for a in revoked] == [str(tree['certs'][2])]
    with app.app_context():
        entry = AuditLog.query.filter(AuditLog.id > top, AuditLog.action == 'cert_revoked').one()
        assert (reason or 'cessationOfOperation') in entry.details
        whole = AuditLog.query.filter(AuditLog.id > top, AuditLog.action == 'ca_tree_deleted').one()
        assert '1 certificate(s) revoked' in whole.details
    # Revoked before any deletion
    assert [a[0] for a in audit].index('cert_revoked') < [a[0] for a in audit].index('cert_deleted')


def test_the_cascade_outside_the_mode_revokes_nothing(app, auth_client, tree):
    preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
    assert preview['cabf_to_revoke'] == 0
    top = _top_audit(app)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['revoked'] == 0
    assert 'cert_revoked' not in [a[0] for a in _audit_since(app, top)]


def test_a_reason_the_br_do_not_allow_is_refused_before_anything(app, auth_client, cabf_sub):
    tree = cabf_sub
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree",
                         json={'confirm': tree['name'], 'revocation_reason': 'certificateHold'})
    assert r.status_code == 400, r.data
    assert _revoked(app, tree['certs'][2]) == (False, None)
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])


def test_a_refused_tree_revokes_nothing(app, auth_client, cabf_sub, monkeypatch):
    from services.ca import tree_deletion
    tree = cabf_sub
    monkeypatch.setattr(tree_deletion, 'MAX_TREE_CERTIFICATES', 3)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 409, r.data
    assert _revoked(app, tree['certs'][2]) == (False, None)


def test_a_deletion_failing_after_the_revocations_says_they_stay(app, auth_client, cabf_sub, monkeypatch):
    tree = cabf_sub
    original = CAService.stage_ca_deletion

    def stage(ca, username, *rest):
        if ca.id == tree['root']:
            raise RuntimeError('refused by the database')
        return original(ca, username, *rest)
    monkeypatch.setattr(CAService, 'stage_ca_deletion', staticmethod(stage))
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 500, r.data
    body = r.get_json()
    assert body['details']['revoked'] == 1
    assert 'nothing was deleted' in body['message'] and '1 certificate(s)' in body['message']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    assert _revoked(app, tree['certs'][2]) == (True, 'cessationOfOperation')


def test_a_certificate_revoked_by_its_record_alone_is_not_revoked_again(app, auth_client, cabf_sub):
    from datetime import timedelta
    from models.revoked_serial import RevokedSerial
    from utils.datetime_utils import utc_now
    from utils.serial_format import canonical_serial
    tree = cabf_sub
    with app.app_context():
        cert = db.session.get(Certificate, tree['certs'][2])
        db.session.add(RevokedSerial(caref=cert.caref, serial_number=canonical_serial(cert.serial_number),
                                     revoke_reason='keyCompromise', revoked_at=utc_now(),
                                     valid_to=utc_now() + timedelta(days=30)))
        db.session.commit()
    preview = auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
    assert preview['cabf_to_revoke'] == 0
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['revoked'] == 0
    assert _present(app, tree) == ([], [])


def test_a_revocation_failing_after_its_commit_is_counted(app, auth_client, cabf_sub, monkeypatch):
    from services.ocsp_service import OCSPService
    tree = cabf_sub
    original, calls = OCSPService.responder_cas_for_certificate, []

    def broken(cert_id):
        # Down once, right after the revocation's commit; the deletion's own call answers
        calls.append(cert_id)
        if len(calls) == 1:
            raise RuntimeError('OCSP cache unreachable')
        return original(cert_id)
    monkeypatch.setattr(OCSPService, 'responder_cas_for_certificate', staticmethod(broken))
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['revoked'] == 1 and calls[0] == tree['certs'][2]
    assert _present(app, tree) == ([], [])


# The revocations the cascade makes first are the caller's own: write:certificates on each CA,
# the revocation policies for anyone but an administrator (#490)

def test_write_certificates_is_weighed_on_each_ca_revoked_first(app, cabf_sub):
    tree = cabf_sub
    world, client = _scoped_client(app, ['delete:cas', 'delete:certificates', 'read:cas'],
                                   scoped=['write:certificates'], ca_ids=[tree['root'], tree['leaf']])
    try:
        preview = client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']
        assert preview['can_delete'] is False
        assert [(b['ca_id'], b['reason'], b['count']) for b in preview['blockers']] == [
            (tree['sub'], 'revoke_out_of_scope', 1)]
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 409, r.data
        assert [b['reason'] for b in r.get_json()['details']['blockers']] == ['revoke_out_of_scope']
        assert _revoked(app, tree['certs'][2]) == (False, None)
        assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
    finally:
        world.clean()


def test_write_certificates_on_the_ca_revoked_first_lets_the_tree_go(app, cabf_sub):
    tree = cabf_sub
    world, client = _scoped_client(app, ['delete:cas', 'delete:certificates', 'read:cas'],
                                   scoped=['write:certificates'], ca_ids=[tree['sub']])
    try:
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 200, r.data
        assert r.get_json()['data']['deleted']['revoked'] == 1
    finally:
        world.clean()


@pytest.fixture
def revocation_policy(app):
    """make(pattern=None): an active policy requiring approval to revoke, on every CA."""
    from models.policy import ApprovalRequest, CertificatePolicy
    made = []

    def make(pattern=None):
        with app.app_context():
            policy = CertificatePolicy(name=f'Tree490 revoke {uuid.uuid4().hex[:6]}', ca_id=None,
                                       requires_approval=True, min_approvers=1, is_active=True, priority=100)
            policy.set_rules({'san_restrictions': {'dns_pattern': pattern}} if pattern else {})
            policy.set_operations(['revocation'])
            db.session.add(policy)
            db.session.commit()
            made.append(policy.id)
            return policy.name
    yield make
    with app.app_context():
        for policy_id in made:
            ApprovalRequest.query.filter_by(policy_id=policy_id).delete()
            CertificatePolicy.query.filter_by(id=policy_id).delete()
        db.session.commit()


ALL_RIGHTS = ['delete:cas', 'delete:certificates', 'write:certificates', 'read:cas', 'read:policies']


def test_a_revocation_policy_holds_a_non_administrator(app, cabf_sub, revocation_policy):
    tree = cabf_sub
    name = revocation_policy()
    world, client = _scoped_client(app, ALL_RIGHTS)
    try:
        [blocker] = client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']['blockers']
        assert (blocker['ca_id'], blocker['reason'], blocker['count'], blocker['names']) == (
            tree['sub'], 'approval', 1, [name])
        assert name in blocker['message'] and 'approval' in blocker['message']
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 409, r.data
        assert _revoked(app, tree['certs'][2]) == (False, None)
    finally:
        world.clean()


def test_an_administrator_is_not_held_by_a_revocation_policy(app, auth_client, cabf_sub, revocation_policy):
    tree = cabf_sub
    revocation_policy()
    assert auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']['can_delete'] is True
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['revoked'] == 1


def test_every_revocation_is_weighed_before_the_first(app, cabf_sub, revocation_policy):
    tree = cabf_sub
    with app.app_context():
        db.session.get(CA, tree['leaf']).cabf_mode = True
        db.session.commit()
        leaf_cn = db.session.get(Certificate, tree['certs'][3]).common_name
    revocation_policy(pattern=leaf_cn)  # holds the leaf's certificate only, revoked after the sub's
    world, client = _scoped_client(app, ALL_RIGHTS)
    try:
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 409, r.data
        assert [(b['ca_id'], b['reason']) for b in r.get_json()['details']['blockers']] == [
            (tree['leaf'], 'approval')]
        assert _revoked(app, tree['certs'][2]) == (False, None)
    finally:
        world.clean()


def test_a_policy_evaluation_that_fails_revokes_nothing(app, cabf_sub, revocation_policy, monkeypatch):
    from services import approval_gate
    tree = cabf_sub
    revocation_policy()

    def broken(cert, partner=None):
        raise RuntimeError('policy store unreachable')
    monkeypatch.setattr(approval_gate, 'revocation_policy_for', broken)
    world, client = _scoped_client(app, ALL_RIGHTS)
    try:
        r = client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 500, r.data
        assert _revoked(app, tree['certs'][2]) == (False, None)
        assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])
        assert client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']['can_delete'] is False
    finally:
        world.clean()


def test_a_pending_revocation_request_is_closed_as_deleted_and_kept(app, auth_client, cabf_sub):
    import json as _json
    from datetime import timedelta
    from models.policy import ApprovalRequest
    from utils.datetime_utils import utc_now
    tree = cabf_sub
    with app.app_context():
        approval = ApprovalRequest(request_type='revocation', status='pending',
                                   request_data=_json.dumps({'certificate_id': tree['certs'][2], 'reason': 'superseded'}),
                                   expires_at=utc_now() + timedelta(days=1))
        db.session.add(approval)
        db.session.commit()
        approval_id = approval.id
    try:
        r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
        assert r.status_code == 200, r.data
        with app.app_context():
            kept = db.session.get(ApprovalRequest, approval_id)
            assert kept is not None
            assert (kept.status, kept.get_approvals()[-1]['comment']) == ('rejected', 'Certificate deleted')
    finally:
        with app.app_context():
            ApprovalRequest.query.filter_by(id=approval_id).delete()
            db.session.commit()


def test_a_held_certificate_of_a_cabf_ca_is_revoked_for_good(app, auth_client, tree):
    from services.cert_service import CertificateService
    with app.app_context():
        CertificateService.revoke_certificate(tree['certs'][2], reason='certificateHold', username='admin')
        db.session.get(CA, tree['sub']).cabf_mode = True
        db.session.commit()
    assert auth_client.get(f"{CAS}/{tree['root']}/delete-tree").get_json()['data']['cabf_to_revoke'] == 1
    top = _top_audit(app)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 200, r.data
    assert r.get_json()['data']['deleted']['revoked'] == 1
    with app.app_context():
        entry = AuditLog.query.filter(AuditLog.id > top, AuditLog.action == 'cert_revoked').one()
        assert 'cessationOfOperation' in entry.details


def test_a_held_certificate_whose_final_revocation_fails_is_not_counted(app, auth_client, tree, monkeypatch):
    """A held certificate's row is already revoked: a final revocation failing before its commit
    leaves it held, so it is not counted and the request fails instead of looping on 409."""
    from services.cert import local_revocation
    from services.cert_service import CertificateService
    with app.app_context():
        CertificateService.revoke_certificate(tree['certs'][2], reason='certificateHold', username='admin')
        db.session.get(CA, tree['sub']).cabf_mode = True
        db.session.commit()

    def broken(*args, **kwargs):
        raise RuntimeError('revocation record refused')
    monkeypatch.setattr(local_revocation, 'note_publication', broken)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 500, r.data
    body = r.get_json()
    assert 'The revocation of a certificate failed' in body['message']
    assert not (body.get('details') or {}).get('revoked')
    assert _revoked(app, tree['certs'][2]) == (True, 'certificateHold')
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])


def test_a_failed_revocation_is_judged_without_reading_the_cas_again(app, auth_client, tree, monkeypatch):
    """After a failed revocation the CA objects may be gone (rolled back, deleted meanwhile): the
    failure is judged on the certificate's row alone, so the answer keeps its own message."""
    from services.cabf import revocation
    from services.cert import local_revocation
    with app.app_context():
        db.session.get(CA, tree['sub']).cabf_mode = True
        db.session.commit()
    real_in_mode = revocation.in_mode
    failed = {'yes': False}

    def in_mode(ca):
        if failed['yes']:
            raise RuntimeError('a CA read after the failure')
        return real_in_mode(ca)

    def broken(*args, **kwargs):
        failed['yes'] = True
        raise RuntimeError('revocation record refused')
    monkeypatch.setattr(revocation, 'in_mode', in_mode)
    monkeypatch.setattr(local_revocation, 'note_publication', broken)
    r = auth_client.post(f"{CAS}/{tree['root']}/delete-tree", json={'confirm': tree['name']})
    assert r.status_code == 500, r.data
    assert 'The revocation of a certificate failed' in r.get_json()['message']
    assert _present(app, tree) == ([tree['root'], tree['sub'], tree['leaf']], tree['certs'])


def test_a_caller_without_a_user_is_held_by_the_revocation_policies(app, cabf_sub, revocation_policy):
    """No actor is no administrator: the policies hold the cascade's revocations, and the actor
    must be passed (a service forgetting it is refused, never let through)."""
    from flask import g
    from services.ca import tree_deletion
    tree = cabf_sub
    revocation_policy()
    with app.test_request_context():
        g.permissions = ['*']
        root = db.session.get(CA, tree['root'])
        assert [b['reason'] for b in tree_deletion.preview(root, None)['blockers']] == ['approval']
        with pytest.raises(tree_deletion.TreeRefused) as refused:
            tree_deletion.delete_tree(tree['root'], tree['name'], 'service', actor=None)
        assert refused.value.status == 409
        assert [b['reason'] for b in refused.value.blockers] == ['approval']
        with pytest.raises(TypeError):
            tree_deletion.preview(root)
        with pytest.raises(TypeError):
            tree_deletion.delete_tree(tree['root'], tree['name'], 'service')
    assert _revoked(app, tree['certs'][2]) == (False, None)
