"""Issue #499: the tag of a CA travels in the archive; one written before 3.12 leaves it as it is."""
import uuid

import pytest

from models import CA, db
from tests.test_backup_cross_installation import PASSWORD, Keys, _installation, _only, _service
from tests.test_restore_replace_dependents import _authority_row


@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_the_tag_is_archived_and_restored(app, tmp_path, mode):
    refid = f'tagged-ca-{uuid.uuid4().hex[:6]}'
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), app.app_context():
        ca, _key, _cert = _authority_row(refid)
        ca.tag = 'Client A'
        db.session.commit()
        blob = _service().create_backup(PASSWORD, include=_only('certificate_authorities'))
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), app.app_context():
        _service().restore_backup(blob, PASSWORD, mode=mode)
        assert CA.query.filter_by(refid=refid).one().tag == 'Client A'


def test_an_archive_without_the_field_leaves_a_ca_untagged_or_as_it_is(app, tmp_path):
    from services.backup.restore.plan import RestorePlan
    new, held = [f'older-archive-{uuid.uuid4().hex[:6]}' for _ in range(2)]
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), app.app_context():
        svc = _service()
        for refid in (new, held):
            _authority_row(refid)
        db.session.commit()
        archived = [{k: v for k, v in svc._ca_row(ca).items() if k != 'tag' and not k.startswith('_')}
                    for ca in CA.query.filter(CA.refid.in_((new, held)))]
        CA.query.filter_by(refid=new).delete()
        CA.query.filter_by(refid=held).one().tag = 'Kept'
        db.session.commit()
        data = {'certificate_authorities': archived}
        svc._restore_cas(data, {'cas': 0}, b'', RestorePlan.build(data))
        db.session.commit()
        assert CA.query.filter_by(refid=new).one().tag is None
        assert CA.query.filter_by(refid=held).one().tag == 'Kept'
