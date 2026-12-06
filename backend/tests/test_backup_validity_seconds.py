"""Issue #477: a template's exact duration and a CA's short-lived exemption travel in the archive;
an archive written before 3.7, which names neither, restores the days alone and the exemption."""
import hashlib
import json
import uuid

from models import CA, db
from models.certificate_template import CertificateTemplate
from tests.backup_v3 import as_v3
from tests.test_backup_cross_installation import PASSWORD, Keys, _installation, _only, _service
from tests.test_restore_replace_dependents import _authority_row


def _as_36(payload):
    """What a 3.6 archive held: the day count alone, no exemption, and the digests of those rows."""
    for section, column in (('certificate_templates', 'validity_seconds'),
                            ('certificate_authorities', 'short_lived_revocation')):
        for row in payload.get(section) or []:
            row.pop(column, None)
        payload['metadata']['section_digests'][section] = hashlib.sha256(
            json.dumps(payload[section], sort_keys=True, default=str).encode()).hexdigest()


def test_the_duration_and_the_exemption_come_back_and_a_36_archive_means_days(app, tmp_path):
    include = _only('certificate_authorities', 'certificate_templates')
    refid, name = f'seconds-ca-{uuid.uuid4().hex[:6]}', f'seconds-tpl-{uuid.uuid4().hex[:6]}'
    with _installation(app, f"sqlite:///{tmp_path / 'source.db'}", Keys(tmp_path, 'source')), \
            app.app_context():
        ca, _key, _cert = _authority_row(refid)
        ca.short_lived_revocation = False
        db.session.add(CertificateTemplate(name=name, template_type='web_server', extensions_template='{}',
                                           validity_days=1, validity_seconds=3600))
        db.session.commit()
        blob = _service().create_backup(PASSWORD, include=include)
    with _installation(app, f"sqlite:///{tmp_path / 'target.db'}", Keys(tmp_path, 'target')), \
            app.app_context():
        _service().restore_backup(blob, PASSWORD, mode='merge')
        template = CertificateTemplate.query.filter_by(name=name).one()
        assert (template.validity_days, template.validity_seconds) == (1, 3600)
        assert CA.query.filter_by(refid=refid).one().short_lived_revocation is False
        _service().restore_backup(as_v3(blob, PASSWORD, edit=_as_36), PASSWORD, mode='merge')
        db.session.expire_all()
        template = CertificateTemplate.query.filter_by(name=name).one()
        assert (template.validity_days, template.validity_seconds) == (1, None)
        assert CA.query.filter_by(refid=refid).one().short_lived_revocation is True
