"""The global search and the dashboard under the CA scope (#464).

Every certificate or CA figure is computed under the caller's scope of the permission that
governs it: an account limited to CA1 finds, counts and charts CA1's rows only, and each counter
equals the total of the matching scoped list. The four dashboard routes that took no permission
answer 0 to an account without the right, instead of the whole park.
"""
import json
import uuid

import pytest
from flask import g

from models import db
from models.policy import ApprovalRequest
from tests.ca_scope_b2_support import MARK, scoped  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')

READ = ('read:certificates', 'read:cas')


def _data(r):
    assert r.status_code == 200, r.data
    return r.get_json()['data']


def test_the_search_finds_nothing_of_the_other_ca(scoped):  # noqa: F811
    client = scoped.client(scoped=READ)
    found = _data(client.get(f'/api/v2/search?q={MARK}&limit=20'))
    assert found['certificates'] == [] and found['cas'] == []
    mine = _data(client.get('/api/v2/search?q=scope-b2-in&limit=20'))
    assert {c['id'] for c in mine['cas']} == {scoped.ca1}
    assert {c['id'] for c in _data(client.get('/api/v2/search?q=example.com&limit=20'))['certificates']} \
        <= {scoped.cert1}


def test_the_search_of_a_global_reader_finds_both(auth_client, scoped):  # noqa: F811
    found = _data(auth_client.get(f'/api/v2/search?q={MARK}&limit=20'))
    assert {c['id'] for c in found['certificates']} == {scoped.cert2}
    assert {c['id'] for c in found['cas']} == {scoped.ca2}


def test_the_search_keeps_to_the_rules_of_the_lists(app, auth_client, scoped):  # noqa: F811
    """Requests as the CSR list (pending: own ones only when limited), archived certificates by their CA."""
    from models import Certificate, User
    user, _role = scoped.account(scoped=READ + ('read:csrs',))
    tag = f'searchrule-{uuid.uuid4().hex[:6]}'
    with app.app_context():
        name = db.session.get(User, user).username
        other = f'someone-else-{uuid.uuid4().hex[:6]}'
        rows = {
            'own': Certificate(refid=str(uuid.uuid4()), descr=f'{tag}-own', csr='x', created_by=name),
            'theirs': Certificate(refid=str(uuid.uuid4()), descr=f'{tag}-theirs', csr='x', created_by=other),
            'theirs_ca1': Certificate(refid=str(uuid.uuid4()), descr=f'{tag}-theirs-ca1', csr='x',
                                      created_by=other, caref=scoped.ref1),
            'archived_ca2': Certificate(refid=str(uuid.uuid4()), descr=f'{tag}-archived', crt='x',
                                        archived=True, caref=scoped.ref2),
        }
        db.session.add_all(rows.values())
        db.session.commit()
        ids = {k: r.id for k, r in rows.items()}
    try:
        client, _ = scoped.world.login(user)
        found = {c['id'] for c in _data(client.get(f'/api/v2/search?q={tag}&limit=20'))['certificates']}
        assert found == {ids['own']}
        blind = scoped.client(scoped=READ)
        assert _data(blind.get(f'/api/v2/search?q={tag}&limit=20'))['certificates'] == []
        user2, _ = scoped.account(permissions=('read:certificates',), scoped=('read:csrs',))
        with app.app_context():
            db.session.get(Certificate, ids['own']).created_by = db.session.get(User, user2).username
            db.session.commit()
        client2, _ = scoped.world.login(user2)
        found = {c['id'] for c in _data(client2.get(f'/api/v2/search?q={tag}&limit=20'))['certificates']}
        assert found == {ids['own'], ids['archived_ca2']}
        everyone = {c['id'] for c in _data(auth_client.get(f'/api/v2/search?q={tag}&limit=20'))['certificates']}
        assert everyone == set(ids.values())
    finally:
        with app.app_context():
            Certificate.query.filter(Certificate.id.in_(ids.values())).delete(synchronize_session=False)
            db.session.commit()


def test_the_counters_equal_the_scoped_lists(scoped):  # noqa: F811
    client = scoped.client(scoped=READ, permissions=('read:dashboard',))
    listed_cas = client.get('/api/v2/cas').get_json()['meta']['total']
    listed_certs = client.get(f'/api/v2/cas/{scoped.ca1}/certificates').get_json()['meta']['total']
    stats = _data(client.get('/api/v2/dashboard/stats'))
    overview = _data(client.get('/api/v2/stats/overview'))
    assert listed_cas == 1 and listed_certs == 1
    assert stats['total_cas'] == overview['total_cas'] == listed_cas
    assert stats['total_certificates'] == overview['total_certs'] == listed_certs
    trend = _data(client.get('/api/v2/dashboard/certificate-trend?days=1'))['trend']
    assert sum(day['issued'] for day in trend) == listed_certs
    expiring = _data(client.get('/api/v2/dashboard/expiring-certs?limit=100'))
    assert {c['id'] for c in expiring} == {scoped.cert1}
    assert {c['id'] for c in _data(client.get('/api/v2/dashboard/recent-cas?limit=100'))} == {scoped.ca1}


def test_an_account_without_the_rights_counts_nothing(scoped):  # noqa: F811
    client = scoped.client(scoped=(), permissions=('read:dashboard',))
    stats = _data(client.get('/api/v2/dashboard/stats'))
    assert (stats['total_cas'], stats['total_certificates'], stats['pending_csrs']) == (0, 0, 0)
    overview = _data(client.get('/api/v2/stats/overview'))
    assert (overview['total_cas'], overview['total_certs']) == (0, 0)
    trend = _data(client.get('/api/v2/dashboard/certificate-trend?days=1'))['trend']
    assert sum(day['issued'] for day in trend) == 0


def test_a_limited_reader_of_requests_counts_its_own_pending_ones(app, auth_client, scoped):  # noqa: F811
    from models import Certificate, User
    user, _role = scoped.account(scoped=READ + ('read:csrs',), permissions=('read:dashboard',))
    with app.app_context():
        name = db.session.get(User, user).username
        rows = [Certificate(refid=str(uuid.uuid4()), descr=f'pending-{who}', csr='pending', created_by=who)
                for who in (name, f'someone-else-{uuid.uuid4().hex[:6]}')]
        db.session.add_all(rows)
        db.session.commit()
        made = [r.id for r in rows]
    try:
        client, _ = scoped.world.login(user)
        assert _data(client.get('/api/v2/dashboard/stats'))['pending_csrs'] == 1
        blind = scoped.client(scoped=READ, permissions=('read:dashboard',))
        assert _data(blind.get('/api/v2/dashboard/stats'))['pending_csrs'] == 0
        assert _data(auth_client.get('/api/v2/dashboard/stats'))['pending_csrs'] >= 2
    finally:
        with app.app_context():
            Certificate.query.filter(Certificate.id.in_(made)).delete(synchronize_session=False)
            db.session.commit()


def test_the_overview_cards_keep_to_the_scope(scoped):  # noqa: F811
    client = scoped.client(scoped=READ, permissions=('read:dashboard',))
    compliance = _data(client.get('/api/v2/dashboard/compliance'))
    assert compliance['total'] == 1
    issuance = _data(client.get('/api/v2/dashboard/issuance?days=1'))
    assert [row['ca_id'] for row in issuance['by_ca']] == [scoped.ca1] and issuance['total'] == 1
    expirations = _data(client.get('/api/v2/dashboard/expirations?days=60'))
    assert expirations['total'] == 1
    revocation = _data(client.get('/api/v2/dashboard/revocation?limit=100'))
    assert {row['ca_id'] for row in revocation['items']} <= {scoped.ca1}
    assert revocation['total'] == 1
    for path in ('compliance', 'issuance?days=1', 'expirations?days=60', 'revocation', 'queue'):
        assert MARK.encode() not in client.get(f'/api/v2/dashboard/{path}').data, path


def test_the_queue_lists_the_requests_of_its_cas(app, scoped):  # noqa: F811
    made = []
    with app.app_context():
        for ca, name in ((scoped.ca1, 'mine'), (scoped.ca2, 'other')):
            row = ApprovalRequest(request_type='certificate', status='pending', ca_id=ca, request_data=json.dumps(
                {'ca_id': ca, 'cn': f'queue-{name}.example.com', 'requested_by': f'{name}-asker', 'csr': 'PEM'}))
            db.session.add(row)
            db.session.flush()
            made.append(row.id)
        db.session.commit()
    try:
        client = scoped.client(scoped=READ + ('read:approvals',), permissions=('read:dashboard',))
        queue = _data(client.get('/api/v2/dashboard/queue'))
        approvals = {i['id'] for i in queue['items'] if i['kind'] == 'approval_pending'}
        assert made[0] in approvals and made[1] not in approvals
        assert queue['counts']['approval_pending'] == len(approvals)
        assert not any(i['id'] == scoped.ca2 for i in queue['items']
                       if i['kind'] in ('crl_due', 'crl_missing', 'ca_expiring'))
        # Named as the approvals page names it, from the requests of its own CAs only
        named = next(i for i in queue['items'] if i['kind'] == 'approval_pending' and i['id'] == made[0])['request']
        page = next(r for r in _data(client.get('/api/v2/approvals')) if r['id'] == made[0])
        assert named == {'id': page['id'], 'request_type': page['request_type'],
                         'requester_username': page['requester_username'],
                         'request_summary': {k: page['request_summary'][k] for k in ('cn', 'common_names', 'reason_only', 'trigger')},
                         'created_at': page['created_at']}
        assert named['request_summary']['cn'] == 'queue-mine.example.com'
        assert 'queue-other.example.com' not in json.dumps(queue)
        # Without read:approvals the kind is neither listed nor counted
        blind = _data(scoped.client(scoped=READ, permissions=('read:dashboard',)).get('/api/v2/dashboard/queue'))
        assert blind['counts']['approval_pending'] == 0
    finally:
        with app.app_context():
            ApprovalRequest.query.filter(ApprovalRequest.id.in_(made)).delete(synchronize_session=False)
            db.session.commit()


def test_the_queue_lists_the_bindings_left_behind_on_its_cas(app, scoped):  # noqa: F811
    """The binding kinds filter on the certificate they join under an alias."""
    from models.deploy import DeployBinding, DeployTarget
    with app.app_context():
        target = DeployTarget(name=f'scope-target-{uuid.uuid4().hex[:6]}', host='192.0.2.1',
                              username='deploy', private_key='unused')
        db.session.add(target)
        db.session.flush()
        rows = [DeployBinding(target_id=target.id, certificate_id=cert, attention_reason='successor_without_key')
                for cert in (scoped.cert1, scoped.cert2)]
        db.session.add_all(rows)
        db.session.commit()
        made, target_id = [r.id for r in rows], target.id
    try:
        client = scoped.client(scoped=READ, permissions=('read:dashboard',))
        queue = _data(client.get('/api/v2/dashboard/queue?kind=deploy_binding_left_behind'))
        assert [i['id'] for i in queue['items']] == [made[0]]
        assert queue['counts']['deploy_binding_left_behind'] == 1
    finally:
        with app.app_context():
            DeployBinding.query.filter(DeployBinding.id.in_(made)).delete(synchronize_session=False)
            db.session.delete(db.session.get(DeployTarget, target_id))
            db.session.commit()


def test_the_renewal_witness_counts_within_the_scope(app, monkeypatch):
    from api.v2 import dashboard
    monkeypatch.setattr(dashboard, '_legacy_detail', lambda read: 7)
    witness = {'state': 'enabled', 'count': None}
    with app.test_request_context('/'):
        g.permissions, g.ca_scope = ['read:certificates'], {}
        assert dashboard._legacy_witness('auto_renewal', witness)['message'] == 'Scheduled (7 pending)'
        g.permissions, g.ca_scope = [], {}
        assert dashboard._legacy_witness('auto_renewal', witness)['message'] == 'Scheduled'


def test_the_status_counts_the_renewals_of_the_scope_only(scoped, monkeypatch):  # noqa: F811
    """read:settings on every CA, read:certificates on CA1: the witness counts CA1's certificates."""
    from services import dashboard_aggregates
    monkeypatch.setattr(dashboard_aggregates, '_renewal_config', lambda: {'enabled': True})
    client = scoped.client(scoped=READ, permissions=('read:settings',))
    status = _data(client.get('/api/v2/dashboard/system-status'))
    assert status['auto_renewal']['message'] == 'Scheduled (1 pending)'
    blind = scoped.client(scoped=(), permissions=('read:settings',))
    assert _data(blind.get('/api/v2/dashboard/system-status'))['auto_renewal']['message'] == 'Scheduled'


@pytest.fixture
def protocol_rows(app, scoped):  # noqa: F811
    """OCSP and CDP on both CAs, an ACME account and a SCEP profile on CA1."""
    from models import CA
    from models.acme_models import AcmeAccount
    from models.scep import ScepProfile
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        before = {c.id: (c.ocsp_enabled, c.cdp_enabled) for c in CA.query.filter(CA.id.in_([scoped.ca1, scoped.ca2]))}
        for ca_id in (scoped.ca1, scoped.ca2):
            row = db.session.get(CA, ca_id)
            row.ocsp_enabled = row.cdp_enabled = True
        account = AcmeAccount(account_id=f'scope-status-{tag}', jwk='{}', jwk_thumbprint=f'scope-status-{tag}')
        profile = ScepProfile(name=f'scope-status-{tag}', url_slug=f'scope-status-{tag}', ca_refid=scoped.ref1)
        db.session.add_all([account, profile])
        db.session.commit()
        made = (account.id, profile.id)
    yield
    with app.app_context():
        for ca_id, (ocsp, cdp) in before.items():
            row = db.session.get(CA, ca_id)
            row.ocsp_enabled, row.cdp_enabled = ocsp, cdp
        db.session.delete(db.session.get(AcmeAccount, made[0]))
        db.session.delete(db.session.get(ScepProfile, made[1]))
        db.session.commit()


def test_the_status_counts_only_what_the_caller_may_read(scoped, protocol_rows):  # noqa: F811
    """CAs under read:cas, protocol counters with read:acme and read:scep, users with read:users."""
    limited = _data(scoped.client(scoped=READ).get('/api/v2/dashboard/system-status'))
    assert limited['ocsp']['message'] == '1 CA(s) with OCSP'
    assert limited['crl']['message'] == '1 CA(s) with CDP'
    blind = _data(scoped.client(scoped=(), permissions=('read:dashboard',)).get('/api/v2/dashboard/system-status'))
    assert (blind['ocsp']['status'], blind['ocsp']['message']) == ('online', 'Enabled')
    assert (blind['crl']['status'], blind['crl']['message']) == ('online', 'Available on demand')
    assert (blind['acme']['status'], blind['acme']['message']) == ('online', 'Enabled')
    assert 'profile' not in blind['scep']['message']
    protocols = _data(scoped.client(scoped=(), permissions=('read:acme', 'read:scep'))
                      .get('/api/v2/dashboard/system-status'))
    assert protocols['acme']['message'].endswith(' accounts')
    assert 'profile(s)' in protocols['scep']['message']


def test_the_overview_counts_accounts_only_for_their_readers(scoped, protocol_rows):  # noqa: F811
    blind = _data(scoped.client(scoped=READ, permissions=('read:dashboard',)).get('/api/v2/stats/overview'))
    assert (blind['acme_accounts'], blind['active_users']) == (0, 0)
    readers = _data(scoped.client(scoped=(), permissions=('read:acme', 'read:users')).get('/api/v2/stats/overview'))
    assert readers['acme_accounts'] >= 1 and readers['active_users'] >= 1


@pytest.fixture
def ca2_valid_to(app, scoped):  # noqa: F811
    """Moves CA2's end of validity ``days`` from now, put back after the test."""
    from datetime import timedelta
    from models import CA
    from utils.datetime_utils import utc_now
    with app.app_context():
        before = db.session.get(CA, scoped.ca2).valid_to

    def _move(days):
        with app.app_context():
            db.session.get(CA, scoped.ca2).valid_to = utc_now() + timedelta(days=days)
            db.session.commit()
    yield _move
    with app.app_context():
        db.session.get(CA, scoped.ca2).valid_to = before
        db.session.commit()


def test_the_expirations_count_the_readable_cas_only(auth_client, scoped, ca2_valid_to):  # noqa: F811
    ca2_valid_to(10)
    every = _data(auth_client.get('/api/v2/dashboard/expirations?days=30'))
    mine = _data(scoped.client(scoped=READ, permissions=('read:dashboard',)).get('/api/v2/dashboard/expirations?days=30'))
    assert every['cas'] >= 1 and mine['cas'] == 0
