"""The overview says one thing of a certificate near its end in its four places: the figure of the 30 days, its
columns, the horizon (all from /expirations) and the queue. All that ends counts; « to renew » is what the queue lists."""
import uuid
from datetime import datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from models import Certificate, db
from tests.conftest import get_json
from tests.dashboard_pem import self_signed
from utils.datetime_utils import utc_now

# Each certificate: source, age and remaining life in hours, « to renew by hand » now
CASES = {
    'short, early in its life': ('manual', 24, 5 * 24, False),
    'short, in its last third': ('manual', 5 * 24, 24, True),
    'short, renewed by its client': ('acme', 5 * 24, 24, False),
    'long, in the window': ('manual', 60 * 24, 20 * 24, True),
    'long, on the last hours of the window': ('manual', 60 * 24, 30 * 24 - 1, True),
    'long, renewed by its client': ('est', 60 * 24, 20 * 24, False),
    'long, past the window': ('manual', 24, 60 * 24, False),
}


def _figures(client, days):
    r = client.get('/api/v2/dashboard/expirations', query_string={'days': days})
    assert r.status_code == 200, r.data
    data = get_json(r)['data']
    queue = get_json(client.get('/api/v2/dashboard/queue'))['data']['counts']['manual_renewal_due']
    return data, queue


@pytest.fixture
def seeded(app, auth_client):
    before = {days: _figures(auth_client, days) for days in (31, 90)}
    made, now = {}, utc_now()
    pem = self_signed(ec.generate_private_key(ec.SECP256R1()))
    with app.app_context():
        for name, (source, age, left, _due) in CASES.items():
            row = Certificate(refid=str(uuid.uuid4()), descr=name, crt=pem, source=source, subject_cn=f'{uuid.uuid4()}.example.com',
                              valid_from=now - timedelta(hours=age), valid_to=now + timedelta(hours=left))
            db.session.add(row)
            db.session.flush()
            made[name] = (row.id, row.valid_to.date().isoformat())
        db.session.commit()
    yield before, made
    with app.app_context():
        Certificate.query.filter(Certificate.id.in_([i for i, _ in made.values()])).delete(synchronize_session=False)
        db.session.commit()


@pytest.mark.parametrize('days', [31, 90])
def test_the_figure_the_columns_the_horizon_and_the_queue_agree(auth_client, seeded, days):
    before, made = seeded
    (was, queued_before), (data, queued) = before[days], _figures(auth_client, days)
    ends = lambda name: datetime.fromisoformat(made[name][1]) < datetime.fromisoformat(data['from']) + timedelta(days=days)  # noqa: E731
    inside = [n for n in CASES if ends(n)]
    due = [n for n in CASES if CASES[n][3]]
    assert data['total'] - was['total'] == len(inside) == {31: 6, 90: 7}[days]
    assert data['to_renew'] - was['to_renew'] == queued - queued_before == len(due)
    # Day by day: a certificate counts where it ends, and is said « to renew » there once it is due
    then = {p['date']: p for p in was['periods']}
    for day in data['periods']:
        here = [n for n in CASES if made[n][1] == day['date']]
        assert day['total'] - then[day['date']]['total'] == len(here), day
        assert day['to_renew'] - then[day['date']]['to_renew'] == len([n for n in here if n in due]), day
    assert sum(p['to_renew'] for p in data['periods']) == data['to_renew']


def test_the_link_of_the_figure_opens_as_many_rows(auth_client, seeded):
    data, _ = _figures(auth_client, 31)
    r = auth_client.get('/api/v2/certificates', query_string={**data['filter_hint'], 'per_page': 1})
    assert get_json(r)['meta']['total'] == data['total']
