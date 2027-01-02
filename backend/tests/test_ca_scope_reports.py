"""Reports and the CA scope (#464).

A report that lists or counts certificates needs read:certificates as well as the audit rights,
and holds only what the caller reads: an audit role without read:certificates no longer exports
the whole park, and one limited to CA1 exports CA1's rows. The audit summary is unchanged.
"""
import json

import pytest

from models import db
from tests.ca_scope_b2_support import MARK, scoped  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_users')

AUDIT = ('read:audit', 'export:audit')
READ = ('read:certificates', 'read:cas')


def _generate(client, report_type):
    return client.post('/api/v2/reports/generate', json={'report_type': report_type, 'params': {'format': 'json'}})


@pytest.mark.parametrize('report_type', ['certificate_inventory', 'expiring_certificates', 'ca_hierarchy',
                                         'compliance_status', 'revoked_certificates'])
def test_a_certificate_report_needs_read_certificates(scoped, report_type):  # noqa: F811
    client = scoped.client(scoped=(), permissions=AUDIT)
    assert _generate(client, report_type).status_code == 403
    assert client.get(f'/api/v2/reports/download/{report_type}').status_code == 403


def test_the_audit_summary_needs_the_audit_rights_only(scoped):  # noqa: F811
    client = scoped.client(scoped=(), permissions=AUDIT)
    assert _generate(client, 'audit_summary').status_code == 200


def test_the_pdf_reports_need_read_certificates(scoped):  # noqa: F811
    client = scoped.client(scoped=(), permissions=AUDIT)
    assert client.get('/api/v2/reports/executive-pdf').status_code == 403
    assert client.post('/api/v2/reports/pdf/generate', json={}).status_code == 403


@pytest.mark.parametrize('report_type', ['certificate_inventory', 'expiring_certificates', 'ca_hierarchy'])
def test_a_limited_report_holds_its_cas_only(auth_client, scoped, report_type):  # noqa: F811
    client = scoped.client(scoped=READ, permissions=AUDIT)
    mine = _generate(client, report_type)
    assert mine.status_code == 200, mine.data
    assert MARK.encode() not in mine.data
    csv = client.get(f'/api/v2/reports/download/{report_type}?days=60')
    assert csv.status_code == 200 and MARK.encode() not in csv.data
    # The same report for a holder on every CA names CA2
    assert MARK.encode() in _generate(auth_client, report_type).data


def test_the_pdf_data_holds_its_cas_only(auth_client, scoped, monkeypatch):  # noqa: F811
    from services.reporting import pdf_report_service
    seen = []

    def build(data, sections=None):
        seen.append((data['total_certs'], {c.id for c in data['expiring_30']}, {c.id for c in data['ca_list']}))
        return b'%PDF'
    monkeypatch.setattr(pdf_report_service, 'build_pdf', build)
    client = scoped.client(scoped=READ, permissions=AUDIT)
    assert client.get('/api/v2/reports/executive-pdf').status_code == 200
    assert auth_client.get('/api/v2/reports/executive-pdf').status_code == 200
    (count, due, cas), (every, _, all_cas) = seen
    assert count == 1 and due == {scoped.cert1} and cas == {scoped.ca1}
    assert every >= 2 and {scoped.ca1, scoped.ca2} <= all_cas


@pytest.fixture
def ca2_valid_to(app, scoped):  # noqa: F811
    """Moves CA2's end of validity ``days`` from now, put back after the test."""
    from datetime import timedelta
    from models import CA
    from utils.datetime_utils import utc_now
    with app.app_context():
        before = db.session.get(CA, scoped.ca2).valid_to

    def _move(days):
        with app.app_context():
            db.session.get(CA, scoped.ca2).valid_to = utc_now() + timedelta(days=days)
            db.session.commit()
    yield _move
    with app.app_context():
        db.session.get(CA, scoped.ca2).valid_to = before
        db.session.commit()


def _expired_cas(r):
    assert r.status_code == 200, r.data
    found = []

    def walk(node):
        if isinstance(node, str) and node.startswith('{'):
            walk(json.loads(node))
        elif isinstance(node, dict):
            if node.get('check') == 'Expired CAs':
                found.append(node['count'])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(r.get_json())
    assert len(found) == 1, r.data
    return found[0]


def test_the_compliance_report_counts_the_readable_expired_cas_only(auth_client, scoped, ca2_valid_to):  # noqa: F811
    ca2_valid_to(-1)
    assert _expired_cas(_generate(auth_client, 'compliance_status')) >= 1
    assert _expired_cas(_generate(scoped.client(scoped=READ, permissions=AUDIT), 'compliance_status')) == 0
