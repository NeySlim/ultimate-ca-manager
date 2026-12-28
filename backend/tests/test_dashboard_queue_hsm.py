"""The work queue lists the HSM providers UCM cannot use: suspended after a refused PIN, or failing."""
import uuid
from datetime import timedelta

import pytest

from models import HsmProvider, db
from services import dashboard_aggregates as agg
from tests.conftest import get_json
from utils.datetime_utils import utc_isoformat, utc_now

KINDS = ('hsm_provider_suspended', 'hsm_provider_failing')
SINCE = utc_now().replace(microsecond=0) - timedelta(hours=2)


@pytest.fixture
def providers(app):
    ids = {}
    with app.app_context():
        for cause in ('credentials_refused', 'timeout', 'unreachable', None):
            row = HsmProvider(name=f'queue-{cause}-{uuid.uuid4().hex[:6]}', type='pkcs11', config='{}',
                              failure_cause=cause, failing_since=SINCE if cause else None,
                              status='error' if cause else 'connected')
            db.session.add(row)
            db.session.flush()
            ids[cause] = row.id
        db.session.commit()
    yield ids
    with app.app_context():
        HsmProvider.query.filter(HsmProvider.id.in_(ids.values())).delete(synchronize_session=False)
        db.session.commit()


def _rows(data):
    return {(i['kind'], i['id']): i for i in data['items'] if i['kind'] in KINDS}


def test_a_suspended_and_a_failing_provider_are_listed(app, providers):
    with app.app_context():
        data = agg.work_queue(db.session, 10_000)
    rows = _rows(data)
    assert set(rows) == {('hsm_provider_suspended', providers['credentials_refused']),
                         ('hsm_provider_failing', providers['timeout']),
                         ('hsm_provider_failing', providers['unreachable'])}
    row = rows['hsm_provider_suspended', providers['credentials_refused']]
    assert row['tier'] == 'critical' and row['due_at'] == utc_isoformat(SINCE)
    assert row['label'].startswith('queue-credentials_refused')
    assert row['href_hint'] == f"/hsm?item={providers['credentials_refused']}"
    assert data['counts']['hsm_provider_suspended'] == 1 and data['counts']['hsm_provider_failing'] == 2


@pytest.mark.parametrize('permissions, seen', [(['read:dashboard', 'read:hsm'], 3), (['read:dashboard'], 0)])
def test_only_who_reads_the_hsm_sees_them(app, providers, permissions, seen):
    from auth.ca_scope import ALL
    with app.app_context():
        assert len(_rows(agg.work_queue(db.session, 10_000, permissions=permissions))) == seen
        data = agg.work_queue(db.session, 10_000, scope=lambda perm: ALL if perm in permissions else frozenset())
        assert len(_rows(data)) == seen
        assert bool(data['counts']['hsm_provider_suspended']) is bool(seen)


def test_the_route_serves_them(auth_client, providers):
    data = get_json(auth_client.get('/api/v2/dashboard/queue?limit=100&kind=hsm_provider_suspended'))['data']
    assert [i['id'] for i in data['items']] == [providers['credentials_refused']]


def test_the_causes_of_many_cas_are_read_in_one_query(app, providers):
    from sqlalchemy import event
    from models import CA, HsmKey
    from services.crl.failures import HSM_UNREACHABLE, signing_block, signing_blocks
    with app.app_context():
        keys = []
        for cause in ('timeout', None):
            for i in range(10):
                keys.append(HsmKey(provider_id=providers[cause], key_identifier=f'{cause}-{i}', label=f'{cause}-{i}',
                                   algorithm='EC-P256', key_type='asymmetric', purpose='signing'))
        db.session.add_all(keys)
        db.session.flush()
        cas = [CA(id=10_000_000 + i, crt='x', hsm_key_id=key.id) for i, key in enumerate(keys)]
        cas += [CA(id=20_000_000, crt='x'), CA(id=20_000_001, crt='x', prv='x', crl_failure='refused')]
        seen = []

        def listener(*args):
            seen.append(args[2])
        event.listen(db.engine, 'before_cursor_execute', listener)
        try:
            blocks = signing_blocks(cas)
        finally:
            event.remove(db.engine, 'before_cursor_execute', listener)
        assert len(seen) == 1, seen
        assert blocks == {ca.id: signing_block(ca) for ca in cas}
        assert [blocks[ca.id] for ca in cas[:20]] == [HSM_UNREACHABLE] * 10 + [None] * 10
        db.session.rollback()
