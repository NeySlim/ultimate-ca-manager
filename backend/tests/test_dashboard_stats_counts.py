"""dashboard/stats and certificates/stats count in one statement what one count() per figure
counted: on a fixed, varied set the responses equal the per-figure reference."""
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event, insert, text

from auth.ca_scope import ALL
from models import CA, Certificate, db
from models.ssh import SSHCertificate, SSHCertificateAuthority
from tests.conftest import get_json
from tests.fresh_app import fresh_app_fixtures
from utils.cert_status import (
    expired_condition, issued_certificates, orphan_condition, pending_requests, revoked_condition,
)
from utils.datetime_utils import utc_now
from tests.own_thread import on_this_thread
from services.cert.chain_revocation import chain_revoked_bucket, sound_expiring_condition, sound_valid_condition

# A database of its own: the figures are compared to a reference over the same rows
app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()


@pytest.fixture(scope='module')
def varied(app):
    """Valid, expiring, expired, revoked, archived, undated, orphan and CSR-only rows, and SSH ones."""
    now = utc_now()
    with app.app_context():
        # A dangling caref is refused by certificates_caref_fkey on PostgreSQL
        gone = None if db.session.get_bind().dialect.name == 'postgresql' else 'gone-ca'
        ca = CA(refid=uuid.uuid4().hex, descr='stats-counts ca', crt='')
        # A revoked CA: its certificates neither revoked nor expired count as chain_revoked (#479)
        revoked_ca = CA(refid=uuid.uuid4().hex, descr='stats-counts revoked ca', crt='', revoked=True)
        db.session.add_all([ca, revoked_ca])
        db.session.flush()
        rows = []
        for i in range(60):
            left = (-40, -1, 3, 20, 29, 31, 200, None)[i % 8]
            rows.append({
                'refid': str(uuid.uuid4()), 'descr': 'stats-counts',
                'crt': (None, '', 'pem')[i % 3] if i % 5 == 0 else 'pem',
                'csr': (None, '', 'csr')[(i // 5) % 3],
                'revoked': i % 7 == 0, 'archived': i % 11 == 0,
                'caref': revoked_ca.refid if i % 13 == 6 else (None, ca.refid, gone)[(i // 2) % 3],
                'source': (None, 'acme', 'est', 'manual')[i % 4],
                'valid_from': now - timedelta(days=50),
                'valid_to': None if left is None else now + timedelta(days=left),
            })
        db.session.execute(insert(Certificate.__table__), rows)
        ssh_ca = SSHCertificateAuthority(descr='stats-counts ssh', ca_type='user', public_key='k',
                                         private_key='k', key_type='ed25519', fingerprint='SHA256:x')
        db.session.add(ssh_ca)
        db.session.flush()
        db.session.execute(insert(SSHCertificate.__table__), [{
            'refid': str(uuid.uuid4()), 'ssh_ca_id': ssh_ca.id, 'cert_type': ('user', 'host', 'other')[i % 3],
            'key_id': f'k{i}', 'public_key': 'k', 'certificate': 'c', 'principals': '[]', 'serial': i + 1,
            'serial_duplicate': False, 'valid_from': now, 'valid_to': now + timedelta(days=1),
            'key_type': 'ed25519', 'fingerprint': 'SHA256:y'} for i in range(7)])
        db.session.commit()


def _get(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def test_dashboard_stats_equal_one_count_per_figure(app, auth_client, varied):
    data = _get(auth_client, '/api/v2/dashboard/stats')
    with app.app_context():
        now = utc_now()
        certs = issued_certificates(scope=ALL)
        since = (now - timedelta(days=30)).isoformat()
        reference = {
            'total_cas': CA.query.count(), 'total_certificates': certs.count(),
            'valid': certs.filter(sound_valid_condition(now)).count(),
            'expiring_soon': certs.filter(sound_expiring_condition(now)).count(),
            'chain_revoked': certs.filter(chain_revoked_bucket(now)).count(),
            'expired': certs.filter(expired_condition(now)).count(),
            'revoked': certs.filter(revoked_condition()).count(),
            'pending_csrs': pending_requests(scope=ALL).count(),
            'acme_renewals': db.session.execute(text('SELECT COUNT(*) FROM acme_orders WHERE created_at >= :d'),
                                                {'d': since}).scalar(),
            'ssh_cas': SSHCertificateAuthority.query.count(), 'ssh_certificates': SSHCertificate.query.count(),
            'ssh_user_certs': SSHCertificate.query.filter_by(cert_type='user').count(),
            'ssh_host_certs': SSHCertificate.query.filter_by(cert_type='host').count(),
        }
    assert data == reference
    # The set reaches every figure, so a figure read from another condition shows
    assert all(reference[k] for k in reference if k != 'acme_renewals'), reference
    assert data['valid'] + data['expiring_soon'] + data['expired'] + data['revoked'] + data['chain_revoked'] \
        == data['total_certificates']


def test_certificate_stats_equal_one_count_per_figure(app, auth_client, varied):
    data = _get(auth_client, '/api/v2/certificates/stats')
    with app.app_context():
        now = utc_now()
        base = issued_certificates(scope=ALL)
        reference = {
            'total': base.count(), 'valid': base.filter(sound_valid_condition(now)).count(),
            'expiring': base.filter(sound_expiring_condition(now)).count(),
            'chain_revoked': base.filter(chain_revoked_bucket(now)).count(),
            'expired': base.filter(expired_condition(now)).count(),
            'revoked': base.filter(revoked_condition()).count(),
            'orphan': base.filter(orphan_condition()).count(),
            'sources': sorted({(s or 'manual') for (s,) in base.with_entities(Certificate.source).distinct()}),
        }
    assert data == reference
    assert all(v for k, v in reference.items() if k != 'orphan' or _engine(app) == 'sqlite'), reference


def _engine(app):
    with app.app_context():
        return db.session.get_bind().dialect.name


@pytest.mark.parametrize('url, most', [('/api/v2/dashboard/stats', 4), ('/api/v2/certificates/stats', 2)])
def test_each_route_counts_its_certificates_in_one_statement(app, auth_client, varied, url, most):
    auth_client.get(url)
    seen = []

    @on_this_thread
    def hook(conn, cursor, statement, *rest):
        # The served cross-certificate check of the chain walk (#479) counts no certificate
        if 'ca_cross_certificates' in statement:
            return
        if 'certificates' in statement or 'ssh_' in statement or 'acme_orders' in statement:
            seen.append(statement)
    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', hook)
        try:
            _get(auth_client, url)
        finally:
            event.remove(db.engine, 'before_cursor_execute', hook)
    on_certificates = [s for s in seen if 'FROM certificates' in s]
    assert len(on_certificates) <= 2, on_certificates
    assert len(seen) <= most, seen
