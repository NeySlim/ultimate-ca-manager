"""#483: a CA's CA/Browser Forum mode travels in the archive; one written before 3.7 leaves it out."""
import hashlib
import json
import uuid
from datetime import datetime

from models import CA, db
from tests.backup_v3 import as_v3
from tests.test_backup_cross_installation import PASSWORD, Keys, _installation, _only, _service
from tests.test_restore_replace_dependents import _authority_row

COLUMNS = ('cabf_mode', 'cabf_validation_type', 'cabf_enabled_at')


def _as_36(payload):
    """What a 3.6 archive held: no mode columns, and the digest of that section."""
    for row in payload.get('certificate_authorities') or []:
        for column in COLUMNS:
            row.pop(column, None)
    payload['metadata']['section_digests']['certificate_authorities'] = hashlib.sha256(
        json.dumps(payload['certificate_authorities'], sort_keys=True, default=str).encode()).hexdigest()


def test_the_mode_comes_back_and_a_36_archive_leaves_it_off(app, tmp_path):
    include = _only('certificate_authorities')
    refid = f'cabf-ca-{uuid.uuid4().hex[:6]}'
    enabled = datetime(2026, 12, 1, 8, 30)
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), \
            app.app_context():
        ca, _key, _cert = _authority_row(refid)
        ca.cabf_mode, ca.cabf_validation_type, ca.cabf_enabled_at = True, 'ov', enabled
        db.session.commit()
        blob = _service().create_backup(PASSWORD, include=include)
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), \
            app.app_context():
        _service().restore_backup(blob, PASSWORD, mode='merge')
        row = CA.query.filter_by(refid=refid).one()
        assert (row.cabf_mode, row.cabf_validation_type, row.cabf_enabled_at) == (True, 'ov', enabled)
        db.session.delete(row)
        db.session.commit()
        _service().restore_backup(as_v3(blob, PASSWORD, edit=_as_36), PASSWORD, mode='merge')
        db.session.expire_all()
        row = CA.query.filter_by(refid=refid).one()
        assert (row.cabf_mode, row.cabf_validation_type, row.cabf_enabled_at) == (False, None, None)
