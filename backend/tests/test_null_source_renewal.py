"""A certificate whose source is NULL renews as a manual one, as the API shows it: the dashboard's
manual-renewal queue follows the same rule as the auto-renewal pass."""
import uuid
from datetime import timedelta

import pytest

from models import Certificate, db
from services.dashboard_aggregates import renewal_conditions
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


@pytest.fixture
def null_source(app):
    now = utc_now()
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr=f'null-src-{uuid.uuid4().hex[:6]}', crt='PEM', prv='eA==',
                          valid_from=now - timedelta(days=95), valid_to=now + timedelta(days=5), revoked=False)
        db.session.add(row)
        db.session.commit()
        # The model fills a None source with its default at insert: write the NULL after
        Certificate.query.filter_by(id=row.id).update({'source': None}, synchronize_session=False)
        db.session.commit()
        assert db.session.get(Certificate, row.id).source is None
        return row.id


@pytest.mark.parametrize('sources, queued', [(['manual', 'acme'], False), (['acme'], True)])
def test_the_manual_renewal_queue_reads_a_null_source_as_manual(app, null_source, sources, queued):
    config = {'enabled': True, 'days_before_expiry': 30, 'renewal_sources': sources, 'declined_ids': []}
    with app.app_context():
        dialect = db.engine.dialect.name
        ids = {c.id for c in Certificate.query.filter(
            *renewal_conditions('manual_renewal_due', utc_now(), config, dialect)).all()}
    assert (null_source in ids) is queued
