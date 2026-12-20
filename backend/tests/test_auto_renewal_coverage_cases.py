"""The deployment assistant says whether automatic renewal takes a certificate; the scheduler decides.

`contracts/auto_renewal_coverage.json` holds the cases both sides answer: the vitest checks the
assistant's reason, this file checks that `get_certificates_for_renewal` retains a certificate built
from each case (its expiry moved inside the renewal window) exactly when the case says `renewable`.
"""
import datetime
import json
import os
import uuid

import pytest

from models import Certificate, db
from services.auto_renewal_service import AutoRenewalService
from utils.datetime_utils import utc_now
from utils.validity import NO_EXPIRY_NOT_AFTER

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTRACT = os.path.join(_REPO, 'contracts', 'auto_renewal_coverage.json')

with open(CONTRACT, encoding='utf-8') as fh:
    _TABLE = json.load(fh)


def _case(raw):
    defaults = _TABLE['defaults']
    settings = raw.get('settings', {})
    return {
        **raw,
        'certificate': {**defaults['certificate'], **raw.get('certificate', {})},
        'settings': None if settings is None else {**defaults['settings'], **settings},
    }


CASES = [_case(raw) for raw in _TABLE['cases']]
CHECKED = [(c, key) for c in CASES for key in ('renewable', 'renewable_when_enabled') if key in c]


def _instant(text):
    return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).replace(tzinfo=None)


def _dates(cert, days_before_expiry):
    """The case's lifetime, ending inside the renewal window from now (or never, for no expiry)."""
    if cert['no_expiry']:
        return utc_now() - datetime.timedelta(days=30), NO_EXPIRY_NOT_AFTER
    lifetime = _instant(cert['valid_to']) - _instant(cert['valid_from'])
    window = min(datetime.timedelta(days=days_before_expiry), lifetime / 3)
    valid_to = utc_now() + window / 2
    return valid_to - lifetime, valid_to


def test_the_table_covers_every_reason_the_assistant_gives():
    reasons = {c['reason'] for c in CASES}
    assert reasons == {'acme_client', 'windows', 'no_key', 'source_excluded', 'too_short',
                       'no_expiry', 'covered', 'disabled', 'unknown'}
    assert any(key == 'renewable' and c['renewable'] for c, key in CHECKED)
    assert any(key == 'renewable' and not c['renewable'] for c, key in CHECKED)


@pytest.mark.parametrize('case,key', CHECKED, ids=[f"{c['id']}-{key}" for c, key in CHECKED])
def test_the_scheduler_retains_a_certificate_as_the_table_says(app, monkeypatch, case, key):
    settings = dict(case['settings'])
    if key == 'renewable_when_enabled':
        settings['enabled'] = True
    monkeypatch.setattr(AutoRenewalService, 'get_renewal_config', staticmethod(lambda: {
        'enabled': settings['enabled'], 'days_before_expiry': settings['days_before_expiry'],
        'renewal_sources': list(settings['renewal_sources'])}))
    cert = case['certificate']
    valid_from, valid_to = _dates(cert, settings['days_before_expiry'])
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        row = Certificate(refid=f'cov-{tag}', descr=f'coverage {case["id"]}', crt='eA==',
                          prv='eA==' if cert['has_private_key'] else None, source=cert['source'],
                          valid_from=valid_from, valid_to=valid_to,
                          windows_profile_id=cert['windows_profile_id'])
        db.session.add(row)
        db.session.commit()
        # The model fills a None source with its default at insert: a stored NULL is written after
        if cert['source'] is None:
            Certificate.query.filter_by(id=row.id).update({'source': None}, synchronize_session=False)
            db.session.commit()
        try:
            due = {c.id for c in AutoRenewalService.get_certificates_for_renewal()}
            assert (row.id in due) is case[key], f"{case['id']}: {key} should be {case[key]}"
        finally:
            Certificate.query.filter_by(id=row.id).delete(synchronize_session=False)
            db.session.commit()
