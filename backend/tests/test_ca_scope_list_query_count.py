"""The lists of roles and groups read their CA scopes in one statement, whatever their number (#464)."""
import threading
import uuid

import pytest
from sqlalchemy import event

from models import db
from models.ca_scope import CustomRoleCAScope, GroupCAScope
from models.group import Group
from models.rbac import CustomRole

LISTS = (('/api/v2/rbac/roles', 'custom_role_ca_scopes'), ('/api/v2/groups', 'group_ca_scopes'))


def _scope_reads(app, client, url, table):
    seen, mine = [], threading.get_ident()

    def hook(conn, cursor, statement, *rest):
        if threading.get_ident() == mine and table in statement:
            seen.append(statement)

    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', hook)
        try:
            response = client.get(url)
        finally:
            event.remove(db.engine, 'before_cursor_execute', hook)
    assert response.status_code == 200, response.data
    return len(seen), response.get_json()['data']


@pytest.fixture
def holders(app, create_ca):
    """Five roles and five groups, each limited to one CA; removed after the test."""
    ca = create_ca(cn=f'scope-qc-{uuid.uuid4().hex[:6]}')['id']
    tag = uuid.uuid4().hex[:6]
    with app.app_context():
        roles = [CustomRole(name=f'scope-qc-{tag}-{i}', permissions=[], scoped_permissions=['read:cas'])
                 for i in range(5)]
        groups = [Group(name=f'scope-qc-{tag}-{i}', permissions=[], scoped_permissions=['read:cas'])
                  for i in range(5)]
        db.session.add_all(roles + groups)
        db.session.flush()
        db.session.add_all([CustomRoleCAScope(role_id=r.id, ca_id=ca) for r in roles]
                           + [GroupCAScope(group_id=g.id, ca_id=ca) for g in groups])
        db.session.commit()
        role_ids, group_ids = [r.id for r in roles], [g.id for g in groups]
    yield ca, set(role_ids), set(group_ids)
    with app.app_context():
        CustomRoleCAScope.query.filter(CustomRoleCAScope.role_id.in_(role_ids)).delete(synchronize_session=False)
        GroupCAScope.query.filter(GroupCAScope.group_id.in_(group_ids)).delete(synchronize_session=False)
        CustomRole.query.filter(CustomRole.id.in_(role_ids)).delete(synchronize_session=False)
        Group.query.filter(Group.id.in_(group_ids)).delete(synchronize_session=False)
        db.session.commit()


@pytest.mark.parametrize('url, table', LISTS)
def test_a_list_reads_the_ca_scopes_once(app, auth_client, holders, url, table):
    ca, role_ids, group_ids = holders
    reads, rows = _scope_reads(app, auth_client, url, table)
    assert reads <= 1, f'{url} read {table} {reads} times'
    mine = role_ids if 'roles' in url else group_ids
    assert {row['id']: row['ca_ids'] for row in rows if row['id'] in mine} == {i: [ca] for i in mine}
