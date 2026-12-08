"""A restore drops the chain repair's stored counts (#475): they described the database before it,
so the strip says the repair has not run until its next pass rather than showing orphans that are gone."""
import json

import pytest

from models import SystemConfig, db
from tests.test_backup_hostile_corpus import PASSWORD, _forged, _service
from tests.test_restore_trust_store_keys import here  # noqa: F401 (fixture)

STATS_KEY = 'chain_repair.last_run'
REQUEST_KEY = 'chain_repair.requested'


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_a_restore_drops_the_counts_of_the_database_before_it(here, mode):  # noqa: F811
    blob = _forged(['trusted_certificates'])
    stale = {'finished_at': '2026-12-08T07:00:00Z', 'stats': {'total_cas': 9, 'orphan_cas': 3}}
    for key, value in ((STATS_KEY, stale), (REQUEST_KEY, {'requested_at': '2026-12-08T07:00:00Z'})):
        db.session.add(SystemConfig(key=key, value=json.dumps(value)))
    db.session.commit()
    _service().restore_backup(blob, PASSWORD, mode=mode)
    db.session.expire_all()
    assert SystemConfig.query.filter_by(key=STATS_KEY).first() is None
    assert SystemConfig.query.filter_by(key=REQUEST_KEY).first() is None
