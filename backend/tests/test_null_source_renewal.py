"""A certificate whose source is NULL renews as a manual one, as the API shows it: the dashboard's
manual-renewal queue follows the same rule as the auto-renewal pass."""
import uuid
from datetime import timedelta

import pytest

from models import Certificate, db
from services.dashboard_aggregates import renewal_conditions
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _stored(app, source):
    """A keyed certificate 5 days from expiry whose stored source is *source* (NULL or empty)."""
    now = utc_now()
    with app.app_context():
        row = Certificate(refid=str(uuid.uuid4()), descr=f'null-src-{uuid.uuid4().hex[:6]}', crt='PEM', prv='eA==',
                          valid_from=now - timedelta(days=95), valid_to=now + timedelta(days=5), revoked=False)
        db.session.add(row)
        db.session.commit()
        # The model fills a None source with its default at insert: write the stored value after
        Certificate.query.filter_by(id=row.id).update({'source': source}, synchronize_session=False)
        db.session.commit()
        assert db.session.get(Certificate, row.id).source == source
        return row.id


@pytest.fixture
def null_source(app):
    return _stored(app, None)


@pytest.mark.parametrize('sources, queued', [(['manual', 'acme'], False), (['acme'], True)])
def test_the_manual_renewal_queue_reads_a_null_source_as_manual(app, null_source, sources, queued):
    config = {'enabled': True, 'days_before_expiry': 30, 'renewal_sources': sources, 'declined_ids': []}
    with app.app_context():
        dialect = db.engine.dialect.name
        ids = {c.id for c in Certificate.query.filter(
            *renewal_conditions('manual_renewal_due', utc_now(), config, dialect)).all()}
    assert (null_source in ids) is queued


@pytest.mark.parametrize('sources, picked', [([], False), (['manual'], True), (['acme'], False)])
def test_an_empty_source_is_a_manual_one_too(app, sources, picked):
    """The API and the waiting count read '' as manual; the pass picks it as such, and none with no source ticked."""
    from services.auto_renewal_service import AutoRenewalService
    rid = _stored(app, '')
    with app.app_context():
        previous = dict(AutoRenewalService.get_renewal_config())
        try:
            AutoRenewalService.set_renewal_config({**previous, 'enabled': True, 'days_before_expiry': 30,
                                                   'renewal_sources': sources})
            assert (rid in [c.id for c in AutoRenewalService.get_certificates_for_renewal()]) is picked
        finally:
            AutoRenewalService.set_renewal_config(previous)


def test_a_null_source_under_a_ca_that_cannot_sign_is_a_blocked_renewal(app):
    """The blocked queue reads a NULL source as manual, as the pass does."""
    from tests.test_dashboard_queue import _ca
    with app.app_context():
        ca = _ca(f'null-src-offline-{uuid.uuid4().hex[:6]}', offline=True, prv='k')
        db.session.commit()
        refid = ca.refid
    rid = _stored(app, None)
    with app.app_context():
        Certificate.query.filter_by(id=rid).update({'caref': refid}, synchronize_session=False)
        db.session.commit()
        config = {'enabled': True, 'days_before_expiry': 30, 'renewal_sources': ['manual'], 'declined_ids': []}
        ids = {c.id for c in Certificate.query.filter(
            *renewal_conditions('auto_renewal_blocked', utc_now(), config, db.engine.dialect.name)).all()}
    assert rid in ids
