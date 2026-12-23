"""Step 206 (#516): a role stored under a built-in role holds itself what the parent's row gave it.

No account gains or loses a right: get_access before, reading the stored rows as 3.11 did, equals
get_access after, reading the built-in roles live. On the application's database, so on SQLite and,
through scripts/ci/pg-app-tests.txt, on PostgreSQL.
"""
import importlib
import json
import logging
import sqlite3

import pytest
from sqlalchemy import text

from auth import permissions as P
from models import User, db
from models.rbac import SYSTEM_ROLE_USERS, CustomRole
from tests.ca_scope_support import world  # noqa: F401 (fixture)
from tests.fresh_app import fresh_app_fixtures

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()

STEP = '206_roles_under_built_in_roles'
TABLE = CustomRole.__tablename__


def _step():
    return importlib.import_module(f'migrations._from_2_254.{STEP}')


def _run(app):
    with app.app_context():
        with db.engine.begin() as conn:
            _step().upgrade(conn.connection.driver_connection if conn.dialect.name == 'sqlite' else conn)
        db.session.expire_all()


def _access(app, user_id):
    with app.app_context():
        access = P.get_access(db.session.get(User, user_id))
        return set(access.global_perms), access.scoped


def _before(app, monkeypatch, user_id):
    """What 3.11 gave: every link by its stored row."""
    with monkeypatch.context() as m:
        m.setattr(P, 'builtin_of', lambda role: None)
        return _access(app, user_id)


def _row(app, role_id):
    with app.app_context():
        row = db.session.get(CustomRole, role_id)
        return row.permissions, row.scoped_permissions, row.inherits_from


@pytest.fixture
def system(app):
    """{name: id} of the seeded system rows, their permissions put back after the test."""
    with app.app_context():
        rows = {r.name: (r.id, list(r.permissions)) for r in CustomRole.query.filter_by(is_system=True)}
    assert set(rows) == set(SYSTEM_ROLE_USERS)
    yield {name: row_id for name, (row_id, _) in rows.items()}
    with app.app_context():
        for row_id, permissions in rows.values():
            db.session.get(CustomRole, row_id).permissions = permissions
        db.session.commit()


def _store(app, role_id, **columns):
    with app.app_context():
        for column, value in columns.items():
            setattr(db.session.get(CustomRole, role_id), column, value)
        db.session.commit()


def test_a_3x_database_without_the_step_runs_it_at_its_next_start():
    from migration_runner import UPGRADE_MIGRATION, pending_steps
    from migrations._from_2_254 import STEPS, recorded
    assert STEPS.index(STEP) == STEPS.index('205_ca_tag') + 1
    assert pending_steps({UPGRADE_MIGRATION, *(recorded(s) for s in STEPS if s != STEP)}) == [STEP]


@pytest.mark.parametrize('name', SYSTEM_ROLE_USERS)
def test_rights_are_the_same_before_and_after(app, world, system, monkeypatch, name):  # noqa: F811
    with app.app_context():
        stored = list(db.session.get(CustomRole, system[name]).permissions)
    child = world.role(permissions=['read:audit', 'read:cas'], parent=system[name])
    grandchild = world.role(permissions=['read:users'], parent=child)
    users = [world.user(custom_role=r) for r in (child, grandchild)]
    before = [_before(app, monkeypatch, u) for u in users]
    given = {p for p in stored if p != '*'}
    assert before == [(given | {'read:audit', 'read:cas'}, {}), (given | {'read:audit', 'read:cas', 'read:users'}, {})]
    _run(app)
    assert [_access(app, u) for u in users] == before
    permissions, _, parent = _row(app, child)
    assert parent is None and len(permissions) == len(set(permissions)) and '*' not in permissions
    # Only the link to the built-in role goes
    assert _row(app, grandchild) == (['read:users'], None, child)


def test_a_row_changed_by_hand_gives_what_it_held_and_old_names_count(app, world, system, monkeypatch):  # noqa: F811
    _store(app, system['Viewer'], permissions=['read:certs', 'write:certificates', 'write:crl', 'write:users', 'read:*'])
    child = world.role(permissions=['write:certs'], parent=system['Viewer'])
    user = world.user(custom_role=child)
    before = _before(app, monkeypatch, user)
    assert before == ({'read:certificates', 'write:certificates', 'write:crl'}, {})
    _run(app)
    assert _access(app, user) == before
    # The old name it held is that permission already; what a role may not grant is not taken over
    assert _row(app, child) == (['write:certs', 'read:certificates', 'write:crl'], None, None)


def test_a_limited_permission_the_parent_gave_everywhere_is_no_longer_limited(app, world, system, monkeypatch):  # noqa: F811
    _store(app, system['Operator'], permissions=['write:cas', 'read:csrs'])
    ca = world.ca()
    child = world.role(scoped=['read:cas', 'read:csrs', 'write:csrs'], ca_ids=[ca], parent=system['Operator'])
    user = world.user(custom_role=child)
    before = _before(app, monkeypatch, user)
    assert before == ({'write:cas', 'read:cas', 'read:csrs'}, {'write:csrs': {ca}})
    _run(app)
    assert _access(app, user) == before
    permissions, scoped, _ = _row(app, child)
    assert permissions == ['write:cas', 'read:csrs', 'read:cas'] and scoped == ['write:csrs']
    from services.rbac_scope import check_overlap, fold_read_cas
    check_overlap(permissions, scoped)
    assert fold_read_cas(permissions, scoped) is None


def test_a_scope_wholly_given_by_the_parent_is_stored_as_none(app, world, system):  # noqa: F811
    child = world.role(scoped=['read:cas'], ca_ids=[world.ca()], parent=system['Viewer'])
    _run(app)
    assert _row(app, child)[1] is None


def test_permissions_encoded_twice_granted_nothing_and_still_do(app, world, system, monkeypatch):  # noqa: F811
    _store(app, system['Viewer'], permissions=['read:crl'])
    child = world.role(parent=system['Viewer'])
    _store(app, child, permissions=json.dumps(['write:cas']))
    user = world.user(custom_role=child)
    before = _before(app, monkeypatch, user)
    assert before == ({'read:crl'}, {})
    _run(app)
    assert _access(app, user) == before


def test_a_second_run_changes_and_names_nothing(app, world, system, caplog):  # noqa: F811
    child = world.role(permissions=['read:audit'], parent=system['Auditor'])
    under_custom = world.role(parent=world.role(permissions=['read:crl']))
    kept = _row(app, under_custom)
    logged = []
    for _ in range(2):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=_step().__name__):
            _run(app)
        logged.append([r.getMessage() for r in caplog.records if r.getMessage().startswith('[206]')])
        logged.append(_row(app, child))
    assert len(logged[0]) == 1 and f"(#{child}): no longer under 'Auditor'" in logged[0][0]
    assert logged[2] == [] and logged[3] == logged[1]
    assert _row(app, under_custom) == kept


def test_the_system_rows_are_left_as_they_are(app, world, system):  # noqa: F811
    with app.app_context():
        before = db.session.execute(text(f'SELECT id, name, CAST(permissions AS TEXT) FROM {TABLE} '
                                         'WHERE is_system ORDER BY id')).fetchall()
    world.role(parent=system['Operator'])
    _run(app)
    with app.app_context():
        assert db.session.execute(text(f'SELECT id, name, CAST(permissions AS TEXT) FROM {TABLE} '
                                       'WHERE is_system ORDER BY id')).fetchall() == before


def test_a_partial_schema_is_read_with_what_it_has():
    conn = sqlite3.connect(':memory:')
    _step().upgrade(conn)
    conn.execute(f'CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, permissions JSON)')
    _step().upgrade(conn)
    conn.execute(f'DROP TABLE {TABLE}')
    # No scoped_permissions: a 2.254 table
    conn.execute(f'CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, permissions JSON, inherits_from INTEGER, '
                 'is_system BOOLEAN)')
    conn.executemany(f'INSERT INTO {TABLE} VALUES (?, ?, ?, ?)', [
        (1, '["read:crl"]', None, 1), (2, None, 1, None), (3, '[]', 99, 0)])
    _step().upgrade(conn)
    assert conn.execute(f'SELECT * FROM {TABLE} ORDER BY id').fetchall() == [
        (1, '["read:crl"]', None, 1), (2, '["read:crl"]', None, None), (3, '[]', 99, 0)]
