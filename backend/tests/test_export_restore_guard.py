"""A restore committed between two reads of an export mixes two databases: no file comes out."""
import base64
import uuid

import pytest
from sqlalchemy import func, insert

from models import AuditLog, Certificate, DiscoveredCertificate, CertificateTemplate, db
from models.truststore import TrustedCertificate
from services import report_service
from services.file_regen_service import advance_generation
from services.report_service import ReportService
from services.reporting import formatters
from tests import report_dataset
from utils import export_slices

MARK = 'eqg-'


@pytest.fixture
def rows(app):
    crt = report_dataset.pems()['p256']
    with app.app_context():
        last_entry = db.session.query(func.max(AuditLog.id)).scalar() or 0
        db.session.execute(insert(Certificate.__table__), [dict(
            refid=str(uuid.uuid4()), descr=f'{MARK}{i}', crt=crt, serial_number=str(8800 + i), revoked=False,
            archived=False, renewed_times=0, no_rev_avail=False) for i in range(11)])
        db.session.execute(insert(AuditLog.__table__), [dict(
            action='create', resource_type='eqg', resource_id=str(i), success=True, foreign_resource=False)
            for i in range(11)])
        db.session.execute(insert(DiscoveredCertificate.__table__), [dict(
            target=f'{MARK}{i}.example', port=443, sni_hostname='', status='unmanaged') for i in range(11)])
        db.session.execute(insert(TrustedCertificate.__table__), [dict(
            name=f'{MARK}{i}', certificate_pem=base64.b64decode(crt).decode(), fingerprint_sha256=f'{8800 + i:064x}',
            purpose='root_ca', subject='CN=guard') for i in range(11)])
        db.session.execute(insert(CertificateTemplate.__table__), [dict(
            name=f'{MARK}{i}', template_type='custom', key_type='RSA-2048', validity_days=90, digest='sha256',
            dn_template='{}', extensions_template='{}', is_system=False) for i in range(11)])
        db.session.commit()
        db.session.remove()
        try:
            yield
        finally:
            db.session.rollback()
            AuditLog.query.filter(AuditLog.id > last_entry).delete(synchronize_session=False)
            Certificate.query.filter(Certificate.descr.like(f'{MARK}%')).delete(synchronize_session=False)
            DiscoveredCertificate.query.filter(DiscoveredCertificate.target.like(f'{MARK}%')).delete(
                synchronize_session=False)
            TrustedCertificate.query.filter(TrustedCertificate.name.like(f'{MARK}%')).delete(
                synchronize_session=False)
            CertificateTemplate.query.filter(CertificateTemplate.name.like(f'{MARK}%')).delete(
                synchronize_session=False)
            db.session.commit()


def _restoring(monkeypatch, module):
    """The first pause commits what a restore does: its files generation, with its rows."""
    done = []

    def restore():
        if not done:
            done.append(True)
            advance_generation()
            db.session.commit()
    monkeypatch.setattr(module, 'give_turn', restore)
    monkeypatch.setattr(module, 'SLICE', 3)
    return done


@pytest.mark.parametrize('url', ['/api/v2/certificates/export?format=pem', '/api/v2/certificates/export?format=p7b',
                                 '/api/v2/audit/export?format=json', '/api/v2/audit/export?format=csv',
                                 '/api/v2/discovery/export?format=csv&search=eqg-',
                                 '/api/v2/truststore/export?format=pem', '/api/v2/truststore/export?format=p7b',
                                 '/api/v2/templates/export'])
def test_a_restore_while_exporting_is_no_file(auth_client, rows, monkeypatch, url):
    done = _restoring(monkeypatch, export_slices)
    response = auth_client.get(url)
    assert done
    assert response.status_code == 500, response.data[:200]
    assert 'Content-Disposition' not in response.headers


@pytest.mark.parametrize('report_type', ['certificate_inventory', 'expiring_certificates'])
def test_a_restore_while_reporting_is_no_report(app, rows, monkeypatch, report_type):
    with app.app_context():
        done = _restoring(monkeypatch, report_service)
        with pytest.raises(export_slices.ExportIncomplete):
            ReportService.generate_report(report_type, {'format': 'csv', 'days': 4000})
        assert done


def test_a_restore_while_the_pdf_is_counted_is_no_report(app, rows, monkeypatch):
    with app.app_context():
        done = _restoring(monkeypatch, formatters)
        with pytest.raises(export_slices.ExportIncomplete):
            formatters.collect_report_data()
        assert done
