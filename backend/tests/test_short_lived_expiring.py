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


def test_no_expiry_e_mail_for_a_short_certificate(app, certificates):
    """D7: a certificate of 7 days or less renews through its protocol, never through an alert."""
    import json
    from models.email_notification import NotificationConfig
    from services.notification.scheduler import NotificationSchedulerMixin
    with app.app_context():
        config = NotificationConfig.query.filter_by(type='cert_expiring').first()
        previous = None
        if not config:
            config = NotificationConfig(type='cert_expiring')
            db.session.add(config)
        else:
            previous = (config.enabled, config.get_alert_days(), config.recipients)
        config.enabled = True
        config.set_alert_days([1, 7, 30])
        config.include_revoked = False
        config.recipients = json.dumps(['ops@example.test'])
        db.session.commit()
        try:
            due = {entry['cert'].id for entry in NotificationSchedulerMixin.check_expiring_certificates()}
            assert certificates['ten_days'] in due
            assert not due & {certificates[k] for k in ('hour_new', 'six_hours_late', 'week_new')}
        finally:
            if previous is None:
                db.session.delete(config)
            else:
                config.enabled, days, config.recipients = previous
                config.set_alert_days(days)
            db.session.commit()


def test_the_validity_score_does_not_penalise_a_short_certificate(app, certificates):
    """D7: a short-lived certificate gets the whole validity score, in Python and in SQL."""
    from sqlalchemy import select
    from services import compliance_sql
    from services.compliance_service import calculate_compliance_score
    with app.app_context():
        now = utc_now()
        ids = [certificates[k] for k in ('hour_new', 'six_hours_late', 'week_new', 'ten_days')]
        sql = dict(db.session.execute(select(Certificate.id, compliance_sql.validity_points(now))
                                      .where(Certificate.id.in_(ids))).all())
        python = {i: calculate_compliance_score(db.session.get(Certificate, i).to_dict())['breakdown']['validity']['score']
                  for i in ids}
    assert sql == python
    assert [python[certificates[k]] for k in ('hour_new', 'six_hours_late', 'week_new')] == [25, 25, 25]
    assert python[certificates['ten_days']] == 5


def _expiring_gauges(app):
    from services.metrics_service import render_metrics
    with app.app_context():
        out = render_metrics()
    lines = [line for line in out.splitlines() if line.startswith('ucm_certificates_expiring{')]
    return {line.split('days="')[1].split('"')[0]: int(line.rsplit(' ', 1)[1]) for line in lines}


def test_the_expiring_gauges_count_a_short_certificate_in_its_last_third_only(app):
    """D7 holds for the Prometheus gauges too: they count what needs renewing."""
    before = _expiring_gauges(app)
    _row(app, 'gauge-hour-new', 15 * 60, HOUR)
    assert _expiring_gauges(app) == before
    _row(app, 'gauge-six-late', 5 * HOUR, HOUR)
    assert _expiring_gauges(app) == {days: n + 1 for days, n in before.items()}


def test_an_mtls_user_certificate_reads_as_the_certificate_list_does(app, certificates):
    from api.v2.user_certificates import _cert_status
    with app.app_context():
        now = utc_now()
        status = {k: _cert_status(db.session.get(Certificate, i), now) for k, i in certificates.items()}
    assert status == {'hour_new': 'valid', 'six_hours_late': 'expiring', 'week_new': 'valid',
                      'ten_days': 'expiring'}
