"""Decision D7 (#477): a short-lived certificate (7 days or less, notBefore to notAfter inclusive) is
« expiring » in the last third of its life only, in the row, the status filter, the stats and the
dashboard, on both engines; the buckets still partition."""
import uuid
from datetime import timedelta

import pytest

from models import Certificate, db
from tests.conftest import get_json
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')

CERTS = '/api/v2/certificates'
HOUR = 3600


def _row(app, label, born, left):
    """A certificate valid from *born* seconds ago for *left* seconds more."""
    now = utc_now()
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr=f'd7-{label}-{uuid.uuid4().hex[:6]}', crt='PEM',
                          valid_from=now - timedelta(seconds=born), valid_to=now + timedelta(seconds=left),
                          revoked=False, source='import')
        db.session.add(row)
        db.session.commit()
        return row.id


def _ids(client, status):
    r = client.get(CERTS, query_string={'status': status, 'per_page': 500})
    assert r.status_code == 200, r.data
    return {c['id']: c['status'] for c in get_json(r)['data']}


@pytest.fixture
def certificates(app):
    return {
        # An hour issued now, backdated 15 minutes: two thirds of its life ahead, valid
        'hour_new': _row(app, 'hour-new', 15 * 60, HOUR),
        # Six hours, one left: in its last third, expiring
        'six_hours_late': _row(app, 'six-late', 5 * HOUR, HOUR),
        # Seven days exactly (604 800 s inclusive), four days left: valid
        'week_new': _row(app, 'week-new', 3 * 86400 - 1, 4 * 86400),
        # Ten days, five left: not short-lived, inside the 30-day window, expiring as before
        'ten_days': _row(app, 'ten-days', 5 * 86400, 5 * 86400),
    }


def test_the_list_rows_and_filters(auth_client, certificates):
    valid, expiring = _ids(auth_client, 'valid'), _ids(auth_client, 'expiring')
    assert certificates['hour_new'] in valid and certificates['hour_new'] not in expiring
    assert certificates['week_new'] in valid and certificates['week_new'] not in expiring
    assert certificates['six_hours_late'] in expiring and certificates['six_hours_late'] not in valid
    assert certificates['ten_days'] in expiring
    assert valid[certificates['hour_new']] == 'valid'
    assert expiring[certificates['six_hours_late']] == 'expiring'


def test_the_stats_and_the_dashboard_count_alike(auth_client, certificates):
    stats = get_json(auth_client.get(f'{CERTS}/stats'))['data']
    assert stats['valid'] == len(_ids(auth_client, 'valid'))
    assert stats['expiring'] == len(_ids(auth_client, 'expiring'))
    assert sum(stats[k] for k in ('valid', 'expiring', 'expired', 'revoked', 'chain_revoked')) == stats['total']
    dash = get_json(auth_client.get('/api/v2/dashboard/stats'))['data']
    assert dash['valid'] == stats['valid'] and dash['expiring_soon'] == stats['expiring']


def test_the_overview_queue_asks_for_renewal_in_the_last_third_only(auth_client, certificates):
    r = auth_client.get('/api/v2/dashboard/queue', query_string={'limit': 100})
    assert r.status_code == 200, r.data
    body = get_json(r)['data']
    items = body['items'] if isinstance(body, dict) else body
    due = {i.get('id') for i in items if i.get('kind') == 'manual_renewal_due'}
    assert certificates['six_hours_late'] in due
    assert certificates['hour_new'] not in due and certificates['week_new'] not in due
