"""A restore committed between two reads of an export mixes two databases: no file comes out."""
import base64
import json
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, insert

from models import AuditLog, Certificate, DiscoveredCertificate, CertificateTemplate, SystemConfig, db
from models.truststore import TrustedCertificate
from services import report_service
from services.email_service import EmailService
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
    _told_to_export_again(response)


def _told_to_export_again(response):
    """As for a database held by another write: 503, Retry-After, a problem document."""
    assert response.status_code == 503, response.data[:200]
    assert response.mimetype == 'application/problem+json'
    assert response.headers['Retry-After'] == '5'
    assert response.get_json()['detail'] == 'The database was restored while this was read: export again.'
    assert 'Content-Disposition' not in response.headers


@pytest.mark.parametrize('method, url, body, module', [
    ('post', '/api/v2/reports/generate', {'report_type': 'certificate_inventory'}, export_slices),
    ('get', '/api/v2/reports/download/certificate_inventory?format=csv', None, export_slices),
    ('get', '/api/v2/reports/download/expiring_certificates?format=json&days=3650', None, export_slices),
    ('get', '/api/v2/reports/executive-pdf', None, formatters),
    ('post', '/api/v2/reports/pdf/generate', {}, formatters),
    ('post', '/api/v2/reports/send-test', {'report_type': 'certificate_inventory', 'recipient': 'ops@example.test'},
     export_slices),
    ('post', '/api/v2/reports/send-test', {'report_type': 'executive_pdf', 'recipient': 'ops@example.test'},
     formatters),
])
def test_a_restore_while_reporting_over_the_api(auth_client, rows, monkeypatch, method, url, body, module):
    done = _restoring(monkeypatch, module)
    response = getattr(auth_client, method)(url, **({} if body is None else {'json': body}))
    assert done
    _told_to_export_again(response)


def test_a_scheduled_report_cut_by_a_restore_is_logged_and_the_next_one_goes(app, rows, monkeypatch, caplog):
    sent, clock = [], [datetime(2027, 3, 1, 8, 0)]
    monkeypatch.setattr(report_service, 'utc_now', lambda: clock[0])
    monkeypatch.setattr(EmailService, 'send_email', staticmethod(lambda **k: (sent.append(k['subject']), (True, ''))[1]))
    keys = ['report_schedule_certificate_inventory', 'report_last_sent_certificate_inventory']
    with app.app_context():
        SystemConfig.query.filter(SystemConfig.key.in_(keys)).delete(synchronize_session=False)
        db.session.add(SystemConfig(key=keys[0], value=json.dumps(
            {'enabled': True, 'recipients': ['ops@example.test'], 'frequency': 'daily', 'time': '08:00'})))
        db.session.commit()
        try:
            done = _restoring(monkeypatch, export_slices)
            report_service.run_scheduled_reports()
            assert done and sent == []
            assert 'restored while this was read' in caplog.text
            clock[0] += timedelta(days=1)
            report_service.run_scheduled_reports()
            assert len(sent) == 1
        finally:
            db.session.rollback()
            SystemConfig.query.filter(SystemConfig.key.in_(keys)).delete(synchronize_session=False)
            db.session.commit()


@pytest.mark.parametrize('report_type', ['certificate_inventory', 'expiring_certificates'])
def test_a_restore_while_reporting_is_no_report(app, rows, monkeypatch, report_type):
    with app.app_context():
        done = _restoring(monkeypatch, export_slices)
        with pytest.raises(export_slices.RestoredWhileRead):
            ReportService.generate_report(report_type, {'format': 'csv', 'days': 4000})
        assert done


def test_a_restore_while_the_pdf_is_counted_is_no_report(app, rows, monkeypatch):
    with app.app_context():
        done = _restoring(monkeypatch, formatters)
        with pytest.raises(export_slices.RestoredWhileRead):
            formatters.collect_report_data()
        assert done
