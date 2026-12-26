"""The stats routes say when each protocol last served a client and last refused one: what the state
line of its page shows. An administrator's own changes are not an operation of the protocol."""
import uuid
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import Certificate, db
from models.audit_log import AuditLog
from models.scep import SCEPRequest
from tests.conftest import get_json
from tests.dashboard_pem import self_signed
from utils.datetime_utils import utc_now

ADMIN = 'protocol-activity-test'


def _stats(client, protocol):
    r = client.get(f'/api/v2/{protocol}/stats')
    assert r.status_code == 200, r.data
    return get_json(r)['data']


@pytest.fixture
def rows(app):
    """Stores rows newer than any other file's, removed afterwards."""
    base = utc_now() + timedelta(hours=1)
    kept = []

    def add(*built):
        with app.app_context():
            db.session.add_all(built)
            db.session.commit()
            kept.extend((type(r), r.id) for r in built)
    yield base, add
    with app.app_context():
        for model, pk in kept:
            db.session.delete(db.session.get(model, pk))
        db.session.commit()


def _audit(action, at, success=True, username='acme'):
    return AuditLog(username=username, action=action, success=success, timestamp=at)


def _is(value, when):
    return value is not None and value.startswith(when.isoformat()[:19])


def test_acme_reads_its_clients_and_not_the_administrator(auth_client, rows):
    base, add = rows
    add(_audit('acme.order.finalize', base, success=False), _audit('acme.order.create', base + timedelta(minutes=1)),
        _audit('acme.eab_credential.create', base + timedelta(minutes=2), username=ADMIN),
        _audit('acme.account.delete', base + timedelta(minutes=2), success=False, username=ADMIN))
    stats = _stats(auth_client, 'acme')
    assert _is(stats['last_operation_at'], base + timedelta(minutes=1))
    assert _is(stats['last_failure_at'], base)


def test_scep_reads_its_requests_and_the_date_of_a_rejection(auth_client, rows):
    base, add = rows
    add(SCEPRequest(transaction_id=f'activity-{uuid.uuid4()}', csr='-', status='rejected', created_at=base,
                    approved_at=base + timedelta(minutes=5)),
        SCEPRequest(transaction_id=f'activity-{uuid.uuid4()}', csr='-', status='pending', created_at=base + timedelta(minutes=9)))
    stats = _stats(auth_client, 'scep')
    assert _is(stats['last_operation_at'], base + timedelta(minutes=9))
    assert _is(stats['last_failure_at'], base + timedelta(minutes=5))


def test_est_reads_its_certificates_and_its_refusals(auth_client, rows):
    base, add = rows
    before = _stats(auth_client, 'est')
    add(Certificate(refid=str(uuid.uuid4()), descr='activity-est', source='est', created_at=base,
                    crt=self_signed(ec.generate_private_key(ec.SECP256R1()))),
        _audit('est_serverkeygen_denied', base - timedelta(minutes=3), success=False, username='x'),
        _audit('est_config_update', base + timedelta(minutes=3), username=ADMIN))
    stats = _stats(auth_client, 'est')
    assert _is(stats['last_operation_at'], base)
    assert _is(stats['last_failure_at'], base - timedelta(minutes=3))
    assert [stats[k] - before[k] for k in ('total', 'successful', 'failed')] == [2, 1, 1]


def test_a_refusal_alone_is_the_last_operation(auth_client, rows):
    base, add = rows
    add(_audit('est_serverkeygen_denied', base, success=False, username='x'))
    stats = _stats(auth_client, 'est')
    assert _is(stats['last_operation_at'], base)


def test_tsa_reads_its_tokens(auth_client, rows):
    base, add = rows
    add(_audit('tsa.timestamp_issued', base), _audit('tsa.timestamp_rejected', base - timedelta(minutes=1), success=False),
        _audit('tsa_config_update', base + timedelta(minutes=3), success=False, username=ADMIN))
    stats = _stats(auth_client, 'tsa')
    assert _is(stats['last_operation_at'], base)
    assert _is(stats['last_failure_at'], base - timedelta(minutes=1))


def test_acme_counts_what_each_view_lists(auth_client):
    """The tabs of the ACME page take their counters from this one answer."""
    stats = _stats(auth_client, 'acme')
    listed = {
        'total_accounts': '/acme/accounts?per_page=1', 'eab_credentials': '/acme/eab-credentials?per_page=1',
        'issued_certificates': '/acme/history?per_page=1&source=acme',
    }
    for key, path in listed.items():
        assert stats[key] == get_json(auth_client.get(f'/api/v2{path}'))['meta']['total'], key
    for key, path in {'total_orders': '/acme/orders?per_page=1', 'devices': '/acme/devices?per_page=1'}.items():
        assert stats[key] == get_json(auth_client.get(f'/api/v2{path}'))['data']['meta']['total'], key
    assert stats['local_domains'] == len(get_json(auth_client.get('/api/v2/acme/local-domains'))['data'])


@pytest.mark.parametrize('query', ['source=external', 'source=acme_client'])
def test_history_groups_what_the_client_obtained(app, auth_client, rows, query):
    """`external` is every certificate obtained from an outside CA, the rows written before acme_client included."""
    base, add = rows
    names = {source: f'activity-{source}-{uuid.uuid4().hex[:8]}' for source in ('acme', 'acme_client', 'letsencrypt')}
    add(*[Certificate(refid=str(uuid.uuid4()), descr=name, subject_cn=name, source=source, created_at=base,
                      crt=self_signed(ec.generate_private_key(ec.SECP256R1()))) for source, name in names.items()])
    listed = {row['common_name'] for row in get_json(auth_client.get(f'/api/v2/acme/history?{query}'))['data']}
    wanted = {'acme_client', 'letsencrypt'} if query == 'source=external' else {'acme_client'}
    assert {s for s, name in names.items() if name in listed} == wanted


def test_acme_settings_name_the_ca_that_signs(app, auth_client, create_ca):
    """The CA chosen, or the first able to sign when none is; none when the chosen one cannot."""
    from models import CA, SystemConfig
    chosen = create_ca(cn=f'Activity CA {uuid.uuid4().hex[:6]}')

    def signing(value):
        with app.app_context():
            row = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
            if row is None:
                row = SystemConfig(key='acme.issuing_ca_id')
                db.session.add(row)
            row.value = value
            db.session.commit()
        return get_json(auth_client.get('/api/v2/acme/settings'))['data']['signing_ca']
    with app.app_context():
        saved = getattr(SystemConfig.query.filter_by(key='acme.issuing_ca_id').first(), 'value', None)
    try:
        assert signing(chosen['refid'])['id'] == chosen['id']
        assert signing('')['name']
        with app.app_context():
            db.session.get(CA, chosen['id']).offline = True
            db.session.commit()
        assert signing(chosen['refid']) is None
    finally:
        signing(saved or '')


def test_acme_orders_count_each_state_whatever_the_state_asked_for(app, auth_client):
    from models.acme_models import AcmeAccount, AcmeOrder
    host = f'states-{uuid.uuid4().hex[:8]}.example.test'
    with app.app_context():
        account = AcmeAccount(jwk='{}', jwk_thumbprint=uuid.uuid4().hex, contact='[]', status='valid')
        db.session.add(account)
        db.session.flush()
        db.session.add_all([AcmeOrder(account_id=account.account_id, status=state, expires=utc_now() + timedelta(days=1),
                                      identifiers=f'[{{"type": "dns", "value": "{host}"}}]') for state in ('pending', 'valid', 'valid')])
        db.session.commit()
        account_id = account.account_id
    try:
        meta = get_json(auth_client.get(f'/api/v2/acme/orders?domain={host}&status=pending'))['data']['meta']
        assert (meta['total'], meta['states']) == (1, {'pending': 1, 'valid': 2})
    finally:
        with app.app_context():
            AcmeOrder.query.filter_by(account_id=account_id).delete()
            AcmeAccount.query.filter_by(account_id=account_id).delete()
            db.session.commit()
