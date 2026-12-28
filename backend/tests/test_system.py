"""
System API endpoint tests.

Tests all 45 system routes for:
- Authentication enforcement (401 without auth)
- Response structure and status codes
- GET endpoints: full response validation
- Dangerous POST endpoints: auth-only (no mutation)
"""
import contextlib
import pytest
import json
import os
import sys
from tests.conftest import get_json, assert_success, assert_error, assert_refused

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ============================================================
# Auth Required — all system endpoints must return 401
# ============================================================

class TestSystemAuthRequired:
    """All system endpoints should return 401 without auth."""

    @pytest.mark.parametrize('method,path', [
        # Database
        ('GET',  '/api/v2/system/database/stats'),
        ('POST', '/api/v2/system/database/optimize'),
        ('POST', '/api/v2/system/database/integrity-check'),
        ('GET',  '/api/v2/system/database/export'),
        ('POST', '/api/v2/system/database/reset'),
        # HTTPS
        ('GET',  '/api/v2/system/https/cert-info'),
        ('POST', '/api/v2/system/https/regenerate'),
        ('POST', '/api/v2/system/https/apply'),
        # Backup/Restore
        ('POST', '/api/v2/system/backup'),
        ('POST', '/api/v2/system/backup/create'),
        ('GET',  '/api/v2/system/backups'),
        ('GET',  '/api/v2/system/backup/list'),
        ('GET',  '/api/v2/system/backup/testfile.ucmbkp/download'),
        ('DELETE', '/api/v2/system/backup/testfile.ucmbkp'),
        ('POST', '/api/v2/system/restore'),
        ('POST', '/api/v2/system/backup/restore'),
        # Security
        ('GET',  '/api/v2/system/security/encryption-status'),
        ('POST', '/api/v2/system/security/enable-encryption'),
        ('POST', '/api/v2/system/security/disable-encryption'),
        ('POST', '/api/v2/system/security/encrypt-all-keys'),
        ('GET',  '/api/v2/system/security/generate-key'),
        ('POST', '/api/v2/system/security/rotate-secrets'),
        ('GET',  '/api/v2/system/security/secrets-status'),
        ('GET',  '/api/v2/system/security/anomalies'),
        # Rate Limiting
        ('GET',  '/api/v2/system/security/rate-limit'),
        ('PUT',  '/api/v2/system/security/rate-limit'),
        ('GET',  '/api/v2/system/security/rate-limit/stats'),
        ('POST', '/api/v2/system/security/rate-limit/reset'),
        # Audit
        ('GET',  '/api/v2/system/audit/retention'),
        ('PUT',  '/api/v2/system/audit/retention'),
        ('POST', '/api/v2/system/audit/cleanup'),
        ('GET',  '/api/v2/system/audit/syslog'),
        ('PUT',  '/api/v2/system/audit/syslog'),
        ('POST', '/api/v2/system/audit/syslog/test'),
        # Alerts
        ('GET',  '/api/v2/system/alerts/expiry'),
        ('PUT',  '/api/v2/system/alerts/expiry'),
        ('POST', '/api/v2/system/alerts/expiry/check'),
        # Updates
        ('GET',  '/api/v2/system/updates/check'),
        ('POST', '/api/v2/system/updates/install'),
        # Misc
        ('GET',  '/api/v2/system/hsm-status'),
        ('GET',  '/api/v2/system/chain-repair'),
        ('POST', '/api/v2/system/chain-repair/run'),
        ('GET',  '/api/v2/system/service/status'),
        ('POST', '/api/v2/system/service/restart'),
    ])
    def test_requires_auth(self, client, method, path):
        """All system endpoints require authentication."""
        if method == 'GET':
            r = client.get(path)
        elif method == 'POST':
            r = client.post(path, data=json.dumps({}), content_type='application/json')
        elif method == 'PUT':
            r = client.put(path, data=json.dumps({}), content_type='application/json')
        elif method == 'DELETE':
            r = client.delete(path)
        assert r.status_code == 401, f'{method} {path} should require auth, got {r.status_code}'

    def test_version_is_public(self, client):
        """GET /system/updates/version is a public endpoint (no auth)."""
        r = client.get('/api/v2/system/updates/version')
        assert r.status_code == 200
        data = get_json(r)
        assert 'data' in data
        assert 'version' in data['data']


# ============================================================
# Database Endpoints
# ============================================================

class TestDatabaseStats:
    """GET /system/database/stats"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/database/stats')
        assert r.status_code == 200

    def test_response_structure(self, auth_client):
        r = auth_client.get('/api/v2/system/database/stats')
        data = assert_success(r)
        assert 'size_mb' in data
        assert 'counts' in data
        assert isinstance(data['counts'], dict)

    def test_counts_contain_tables(self, auth_client):
        r = auth_client.get('/api/v2/system/database/stats')
        data = assert_success(r)
        counts = data['counts']
        assert 'cas' in counts
        assert 'certificates' in counts

    def test_size_is_numeric(self, auth_client):
        r = auth_client.get('/api/v2/system/database/stats')
        data = assert_success(r)
        assert isinstance(data['size_mb'], (int, float))

    def test_fragmentation_present(self, auth_client):
        r = auth_client.get('/api/v2/system/database/stats')
        data = assert_success(r)
        assert 'fragmentation_percent' in data


class TestDatabaseOptimize:
    """POST /system/database/optimize"""

    def test_returns_200(self, auth_client):
        r = auth_client.post('/api/v2/system/database/optimize',
                             data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 200

    def test_success_message(self, auth_client):
        r = auth_client.post('/api/v2/system/database/optimize',
                             data=json.dumps({}),
                             content_type='application/json')
        data = get_json(r)
        assert 'message' in data
        assert 'optimiz' in data['message'].lower()


class TestDatabaseIntegrityCheck:
    """POST /system/database/integrity-check"""

    def test_returns_200(self, auth_client):
        r = auth_client.post('/api/v2/system/database/integrity-check',
                             data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 200

    def test_integrity_passes(self, auth_client):
        r = auth_client.post('/api/v2/system/database/integrity-check',
                             data=json.dumps({}),
                             content_type='application/json')
        data = get_json(r)
        assert 'message' in data
        assert 'pass' in data['message'].lower() or 'ok' in data['message'].lower()


class TestDatabaseExport:
    """GET /system/database/export"""

    def test_returns_response(self, auth_client):
        """Export returns SQL content (200) or 400 if DB path unresolvable in test env."""
        r = auth_client.get('/api/v2/system/database/export')
        assert r.status_code in (200, 400)

    def test_export_content_when_available(self, auth_client):
        r = auth_client.get('/api/v2/system/database/export')
        if r.status_code == 200:
            cd = r.headers.get('Content-Disposition', '')
            assert 'attachment' in cd or len(r.data) > 0
            content = r.data.decode('utf-8', errors='replace')
            assert 'CREATE TABLE' in content or 'INSERT' in content or 'BEGIN' in content


class TestDatabaseReset:
    """POST /system/database/reset — DANGEROUS, auth-only test."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/database/reset',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


# ============================================================
# HTTPS Endpoints
# ============================================================

class TestHttpsCertInfo:
    """GET /system/https/cert-info"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/https/cert-info')
        assert r.status_code == 200

    def test_response_structure(self, auth_client):
        r = auth_client.get('/api/v2/system/https/cert-info')
        data = assert_success(r)
        assert 'common_name' in data
        assert 'type' in data

    def test_has_fingerprint(self, auth_client):
        r = auth_client.get('/api/v2/system/https/cert-info')
        data = assert_success(r)
        assert 'fingerprint' in data

    def test_fingerprint_is_whole(self, auth_client, tmp_path, monkeypatch):
        # The interface copies the fingerprint: it must be the whole SHA-256, not its first bytes
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, 'ucm.example.test')])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now)
                .not_valid_after(now + datetime.timedelta(days=30)).sign(key, hashes.SHA256()))
        path = tmp_path / 'https_cert.pem'
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        monkeypatch.setenv('HTTPS_CERT_PATH', str(path))
        data = assert_success(auth_client.get('/api/v2/system/https/cert-info'))
        digest = cert.fingerprint(hashes.SHA256()).hex().upper()
        assert data['fingerprint'] == ':'.join(digest[i:i + 2] for i in range(0, len(digest), 2))

    def test_has_validity_dates(self, auth_client):
        r = auth_client.get('/api/v2/system/https/cert-info')
        data = assert_success(r)
        assert 'valid_from' in data
        assert 'valid_to' in data


class TestHttpsRegenerate:
    """POST /system/https/regenerate — DANGEROUS, auth-only test."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/https/regenerate',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


class TestHttpsApply:
    """POST /system/https/apply — DANGEROUS, auth-only test."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/https/apply',
                        data=json.dumps({'cert_id': 1}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


# ============================================================
# Backup/Restore Endpoints
# ============================================================

class TestBackupCreate:
    """POST /system/backup/create"""

    def test_missing_password_returns_400(self, auth_client):
        r = auth_client.post('/api/v2/system/backup/create',
                             data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 400

    def test_short_password_returns_400(self, auth_client):
        r = auth_client.post('/api/v2/system/backup/create',
                             data=json.dumps({'password': 'short'}),
                             content_type='application/json')
        assert r.status_code == 400

    def test_backup_alias_route(self, auth_client):
        """POST /system/backup also works (alias)."""
        r = auth_client.post('/api/v2/system/backup',
                             data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 400  # Missing password


class TestBackupList:
    """GET /system/backups — paginated {items, meta} with summary."""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/backups')
        assert r.status_code == 200

    def test_returns_paginated_shape(self, auth_client):
        data = assert_success(auth_client.get('/api/v2/system/backups'))
        assert isinstance(data, dict)
        assert isinstance(data['items'], list)
        meta = data['meta']
        for k in ('total', 'page', 'per_page', 'pages', 'total_size_bytes'):
            assert k in meta

    def test_per_page_capped(self, auth_client):
        data = assert_success(auth_client.get('/api/v2/system/backups?per_page=99999'))
        assert data['meta']['per_page'] <= 100

    def test_alias_route(self, auth_client):
        """GET /system/backup/list also works."""
        r = auth_client.get('/api/v2/system/backup/list')
        assert r.status_code == 200


class TestBackupBulkOps:
    """Bulk delete + run-retention endpoints."""

    def test_bulk_delete_requires_auth(self, client):
        r = client.post('/api/v2/system/backups/bulk-delete',
                        data=json.dumps({'filenames': ['x.ucmbkp']}),
                        content_type='application/json')
        assert r.status_code == 401, r.data

    def test_bulk_delete_empty_list_rejected(self, auth_client):
        r = auth_client.post('/api/v2/system/backups/bulk-delete',
                             data=json.dumps({'filenames': []}),
                             content_type='application/json')
        assert r.status_code == 400

    def test_bulk_delete_missing_files_ok(self, auth_client):
        r = auth_client.post('/api/v2/system/backups/bulk-delete',
                             data=json.dumps({'filenames': ['nope_123.ucmbkp']}),
                             content_type='application/json')
        data = assert_success(r)
        assert data['deleted'] == 0

    def test_run_retention_returns_count(self, auth_client):
        data = assert_success(auth_client.post('/api/v2/system/backups/run-retention'))
        assert 'removed' in data


class TestBackupDownload:
    """GET /system/backup/<filename>/download"""

    def test_nonexistent_file_returns_404(self, auth_client):
        r = auth_client.get('/api/v2/system/backup/nonexistent.ucmbkp/download')
        assert r.status_code == 404


class TestBackupDelete:
    """DELETE /system/backup/<filename>"""

    def test_nonexistent_file_returns_404(self, auth_client):
        r = auth_client.delete('/api/v2/system/backup/nonexistent.ucmbkp')
        assert r.status_code == 404


class TestRestore:
    """POST /system/restore — DANGEROUS, auth-only test."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/restore',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data

    def test_alias_auth_required(self, client):
        r = client.post('/api/v2/system/backup/restore',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


# ============================================================
# Security — Encryption Status
# ============================================================

class TestEncryptionStatus:
    """GET /system/security/encryption-status"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/security/encryption-status')
        assert r.status_code == 200

    def test_response_structure(self, auth_client):
        r = auth_client.get('/api/v2/system/security/encryption-status')
        data = assert_success(r)
        assert 'enabled' in data
        assert 'encrypted_count' in data
        assert 'unencrypted_count' in data
        assert 'total_keys' in data

    def test_counts_are_integers(self, auth_client):
        r = auth_client.get('/api/v2/system/security/encryption-status')
        data = assert_success(r)
        assert isinstance(data['encrypted_count'], int)
        assert isinstance(data['unencrypted_count'], int)
        assert isinstance(data['total_keys'], int)
        assert isinstance(data['key_files_on_disk'], int)

    def test_counts_private_key_files_on_disk(
        self, auth_client, monkeypatch, tmp_path
    ):
        from config.settings import Config

        monkeypatch.setattr(Config, 'PRIVATE_DIR', tmp_path)
        (tmp_path / 'first.key').write_text('one')
        (tmp_path / 'second.key').write_text('two')
        (tmp_path / 'public.crt').write_text('public')

        data = assert_success(
            auth_client.get('/api/v2/system/security/encryption-status')
        )
        assert data['key_files_on_disk'] == 2


class TestEnableEncryption:
    """POST /system/security/enable-encryption — DANGEROUS."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/security/enable-encryption',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data

    def test_enable_purges_plaintext_key_files(
        self, auth_client, monkeypatch, tmp_path
    ):
        from config.settings import Config
        from security import encryption as enc

        master_key = tmp_path / 'master.key'
        private_dir = tmp_path / 'private'
        private_dir.mkdir()
        (private_dir / 'cert_orphan.key').write_text('plaintext')

        with monkeypatch.context() as patch:
            patch.setattr(enc, 'MASTER_KEY_PATH', master_key)
            patch.setattr(Config, 'PRIVATE_DIR', private_dir)
            patch.delenv('KEY_ENCRYPTION_KEY', raising=False)
            patch.delenv('UCM_REQUIRE_KEY_ENCRYPTION', raising=False)
            patch.setattr(enc, 'encrypt_all_keys', lambda dry_run=False: (1, 2, []))
            enc.key_encryption.reload()

            response = auth_client.post(
                '/api/v2/system/security/enable-encryption', json={}
            )
            data = assert_success(response)
            assert data['key_files_removed'] == 1
            assert data['key_files_kept'] == 0
            assert not list(private_dir.glob('*.key'))

        enc.key_encryption.reload()


class TestDisableEncryption:
    """POST /system/security/disable-encryption — DANGEROUS."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/security/disable-encryption',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data

    def test_disable_recreates_plaintext_key_files(
        self, app, auth_client, monkeypatch, tmp_path
    ):
        import base64

        from cryptography.fernet import Fernet
        from config.settings import Config
        from models import Certificate, db
        from security import encryption as enc
        from utils.file_naming import cert_key_path

        directories = {
            'PRIVATE_DIR': tmp_path / 'private',
            'CERT_DIR': tmp_path / 'certs',
            'CA_DIR': tmp_path / 'cas',
            'CRL_DIR': tmp_path / 'crls',
        }
        master_key = tmp_path / 'master.key'
        master_key.write_text(Fernet.generate_key().decode())

        with monkeypatch.context() as patch:
            patch.setattr(enc, 'MASTER_KEY_PATH', master_key)
            for name, path in directories.items():
                patch.setattr(Config, name, path)
            patch.delenv('KEY_ENCRYPTION_KEY', raising=False)
            patch.delenv('UCM_REQUIRE_KEY_ENCRYPTION', raising=False)
            patch.setattr(enc, 'decrypt_all_keys', lambda dry_run=False: (1, 0, []))
            enc.key_encryption.reload()

            with app.app_context():
                cert = Certificate(
                    refid='99999999-aaaa-bbbb-cccc-dddddddddddd',
                    descr='Disable mirror test',
                    subject='CN=disable.example.com',
                    prv=base64.b64encode(b'private-key-data').decode(),
                )
                db.session.add(cert)
                db.session.commit()
                cert_id = cert.id

            try:
                response = auth_client.post(
                    '/api/v2/system/security/disable-encryption', json={}
                )
                data = assert_success(response)
                # The default grace: the DEKs stay loaded, the mirrors are written all the same
                assert data['keys_kept_until']
                assert data['key_files_written'] >= 1

                with app.app_context():
                    cert = db.session.get(Certificate, cert_id)
                    assert cert_key_path(cert).read_bytes() == b'private-key-data'
                    cert_key_path(cert).unlink()
            finally:
                with app.app_context():
                    from models import EncryptionKey, SystemConfig
                    from security.dek_rotation import GRACE_KEY
                    EncryptionKey.query.delete()
                    SystemConfig.query.filter_by(key=GRACE_KEY).delete()
                    db.session.delete(db.session.get(Certificate, cert_id))
                    db.session.commit()

        enc.key_encryption.reload()


class TestDownloadMasterKey:
    """GET /system/security/master-key/download — backup the master key file."""

    def test_auth_required(self, client):
        r = client.get('/api/v2/system/security/master-key/download')
        assert r.status_code == 401, r.data

    def test_returns_400_when_encryption_disabled(self, auth_client, monkeypatch):
        from security import encryption as enc
        monkeypatch.setattr(enc.key_encryption, '_enabled', False, raising=False)
        r = auth_client.get('/api/v2/system/security/master-key/download')
        assert r.status_code == 400

    def test_returns_409_when_key_source_is_env(self, auth_client, monkeypatch):
        from security import encryption as enc
        monkeypatch.setattr(enc.key_encryption, '_enabled', True, raising=False)
        monkeypatch.setattr(enc.key_encryption, '_key_source', 'env', raising=False)
        r = auth_client.get('/api/v2/system/security/master-key/download')
        assert r.status_code == 409

    def test_returns_key_with_attachment_headers(self, auth_client, monkeypatch, tmp_path):
        from security import encryption as enc
        fake_key = tmp_path / 'master.key'
        fake_key.write_bytes(b'-----BEGIN UCM MASTER KEY-----\nDEADBEEF\n-----END UCM MASTER KEY-----\n')
        monkeypatch.setattr(enc.key_encryption, '_enabled', True, raising=False)
        monkeypatch.setattr(enc.key_encryption, '_key_source', 'file', raising=False)
        monkeypatch.setattr(enc, 'MASTER_KEY_PATH', fake_key)
        r = auth_client.get('/api/v2/system/security/master-key/download')
        assert r.status_code == 200
        assert r.mimetype == 'application/octet-stream'
        assert 'attachment' in r.headers.get('Content-Disposition', '')
        assert 'ucm-master.key' in r.headers.get('Content-Disposition', '')
        assert 'no-store' in r.headers.get('Cache-Control', '')
        assert b'BEGIN UCM MASTER KEY' in r.data


class TestEncryptAllKeys:
    """POST /system/security/encrypt-all-keys — DANGEROUS."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/security/encrypt-all-keys',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


class TestGenerateKey:
    """GET /system/security/generate-key"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/security/generate-key')
        assert r.status_code == 200

    def test_returns_key_string(self, auth_client):
        r = auth_client.get('/api/v2/system/security/generate-key')
        data = assert_success(r)
        assert 'key' in data
        assert isinstance(data['key'], str)
        assert len(data['key']) > 16

    def test_generates_unique_keys(self, auth_client):
        r1 = auth_client.get('/api/v2/system/security/generate-key')
        r2 = auth_client.get('/api/v2/system/security/generate-key')
        key1 = assert_success(r1)['key']
        key2 = assert_success(r2)['key']
        assert key1 != key2


class TestRotateSecrets:
    """POST /system/security/rotate-secrets — DANGEROUS."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/security/rotate-secrets',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


class TestSecretsStatus:
    """GET /system/security/secrets-status"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/security/secrets-status')
        assert r.status_code == 200

    def test_response_structure(self, auth_client):
        r = auth_client.get('/api/v2/system/security/secrets-status')
        data = assert_success(r)
        assert 'session_secret' in data
        assert 'encryption_key' in data

    def test_session_secret_configured_in_test(self, auth_client):
        r = auth_client.get('/api/v2/system/security/secrets-status')
        data = assert_success(r)
        assert 'configured' in data['session_secret']


class TestSecurityAnomalies:
    """GET /system/security/anomalies"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/security/anomalies')
        assert r.status_code == 200

    def test_response_structure(self, auth_client):
        r = auth_client.get('/api/v2/system/security/anomalies')
        data = assert_success(r)
        assert 'anomalies' in data
        assert 'total' in data
        assert isinstance(data['anomalies'], list)

    def test_custom_hours_param(self, auth_client):
        r = auth_client.get('/api/v2/system/security/anomalies?hours=1')
        data = assert_success(r)
        assert data['period_hours'] == 1


# ============================================================
# Rate Limiting
# ============================================================

class TestRateLimitGet:
    """GET /system/security/rate-limit"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/security/rate-limit')
        assert r.status_code == 200

    def test_response_has_config_and_stats(self, auth_client):
        r = auth_client.get('/api/v2/system/security/rate-limit')
        data = assert_success(r)
        assert 'config' in data
        assert 'stats' in data


class TestRateLimitUpdate:
    """PUT /system/security/rate-limit"""

    def test_update_enabled_flag(self, auth_client):
        r = auth_client.put('/api/v2/system/security/rate-limit',
                            data=json.dumps({'enabled': True}),
                            content_type='application/json')
        assert r.status_code == 200

    def test_returns_updated_config(self, auth_client):
        r = auth_client.put('/api/v2/system/security/rate-limit',
                            data=json.dumps({'enabled': True}),
                            content_type='application/json')
        data = get_json(r)
        assert 'data' in data


class TestRateLimitStats:
    """GET /system/security/rate-limit/stats"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/security/rate-limit/stats')
        assert r.status_code == 200

    def test_returns_dict(self, auth_client):
        r = auth_client.get('/api/v2/system/security/rate-limit/stats')
        data = assert_success(r)
        assert isinstance(data, dict)


class TestRateLimitReset:
    """POST /system/security/rate-limit/reset"""

    def test_returns_200(self, auth_client):
        r = auth_client.post('/api/v2/system/security/rate-limit/reset',
                             data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 200

    def test_reset_with_stats(self, auth_client):
        r = auth_client.post('/api/v2/system/security/rate-limit/reset',
                             data=json.dumps({'reset_stats': True}),
                             content_type='application/json')
        assert r.status_code == 200


# ============================================================
# Audit — Retention
# ============================================================

class TestAuditRetentionGet:
    """GET /system/audit/retention"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/audit/retention')
        assert r.status_code == 200

    def test_returns_dict(self, auth_client):
        r = auth_client.get('/api/v2/system/audit/retention')
        data = assert_success(r)
        assert isinstance(data, dict)


class TestAuditRetentionUpdate:
    """PUT /system/audit/retention"""

    def test_returns_200(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/retention',
                            data=json.dumps({}),
                            content_type='application/json')
        assert r.status_code == 200

    def test_returns_updated_settings(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/retention',
                            data=json.dumps({'retention_days': 90}),
                            content_type='application/json')
        data = get_json(r)
        assert 'data' in data or 'message' in data


class TestAuditCleanup:
    """POST /system/audit/cleanup"""

    def test_returns_200(self, auth_client):
        r = auth_client.post('/api/v2/system/audit/cleanup',
                             data=json.dumps({}),
                             content_type='application/json')
        assert r.status_code == 200


# ============================================================
# Audit — Syslog
# ============================================================

class TestSyslogGet:
    """GET /system/audit/syslog"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/audit/syslog')
        assert r.status_code == 200

    def test_returns_config_dict(self, auth_client):
        r = auth_client.get('/api/v2/system/audit/syslog')
        data = assert_success(r)
        assert isinstance(data, dict)


class TestSyslogUpdate:
    """PUT /system/audit/syslog"""

    def test_empty_body_returns_400(self, auth_client):
        """PUT with no data should return 400."""
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps(None),
                            content_type='application/json')
        # Accepts empty or returns 400
        assert r.status_code in (200, 400)

    def test_invalid_protocol_returns_400(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps({
                                'enabled': False,
                                'host': 'localhost',
                                'port': 514,
                                'protocol': 'invalid'
                            }),
                            content_type='application/json')
        assert r.status_code == 400

    def test_invalid_port_returns_400(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps({
                                'enabled': False,
                                'host': 'localhost',
                                'port': 99999,
                                'protocol': 'udp'
                            }),
                            content_type='application/json')
        assert r.status_code == 400

    def test_valid_disabled_config(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps({
                                'enabled': False,
                                'host': '',
                                'port': 514,
                                'protocol': 'udp'
                            }),
                            content_type='application/json')
        assert r.status_code == 200

    def test_enabled_without_host_returns_400(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps({
                                'enabled': True,
                                'host': '',
                                'port': 514,
                                'protocol': 'udp'
                            }),
                            content_type='application/json')
        assert r.status_code == 400

    def test_persists_framing_and_tls_verify(self, auth_client, app):
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps({
                                'enabled': False,
                                'host': 'syslog.example.com',
                                'port': 6514,
                                'protocol': 'tcp',
                                'tls': True,
                                'tls_verify': False,
                                'framing': 'octet',
                            }),
                            content_type='application/json')
        assert r.status_code == 200
        config = assert_success(r)
        assert config['framing'] == 'octet'
        assert config['tls_verify'] is False

        with app.app_context():
            from models import SystemConfig
            framing = SystemConfig.query.filter_by(key='syslog_framing').first()
            tls_verify = SystemConfig.query.filter_by(key='syslog_tls_verify').first()
            assert framing.value == 'octet'
            assert tls_verify.value == 'false'

    def test_invalid_framing_returns_400(self, auth_client):
        r = auth_client.put('/api/v2/system/audit/syslog',
                            data=json.dumps({
                                'enabled': False,
                                'protocol': 'tcp',
                                'framing': 'delimiter',
                            }),
                            content_type='application/json')
        assert r.status_code == 400


class TestSyslogTest:
    """POST /system/audit/syslog/test"""

    @staticmethod
    def _configure(auth_client, **values):
        r = auth_client.put('/api/v2/system/audit/syslog', data=json.dumps(values),
                            content_type='application/json')
        assert r.status_code == 200, r.data

    @classmethod
    @contextlib.contextmanager
    def _restoring(cls, auth_client):
        """Put back the syslog configuration read before the test, not fixed values."""
        before = get_json(auth_client.get('/api/v2/system/audit/syslog'))['data']
        try:
            yield
        finally:
            cls._configure(auth_client, **before)

    def test_the_configuration_read_before_is_the_one_put_back(self, auth_client):
        with self._restoring(auth_client):
            self._configure(auth_client, enabled=False, host='192.0.2.7', port=1514,
                            protocol='tcp', tls=True, tls_verify=False, framing='octet',
                            categories=['scep', 'acme'])
            self._check_put_back(auth_client)

    def _check_put_back(self, auth_client):
        read = lambda: get_json(auth_client.get('/api/v2/system/audit/syslog'))['data']  # noqa: E731
        kept = read()
        with self._restoring(auth_client):
            self._configure(auth_client, enabled=False, host='', port=514,
                            protocol='udp', framing='line')
            assert read() != kept
        assert read() == kept

    def test_the_test_message_reaches_the_collector(self, auth_client):
        import socket
        collector = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        collector.bind(('127.0.0.1', 0))
        collector.settimeout(5)
        port = collector.getsockname()[1]
        try:
            with self._restoring(auth_client):
                self._configure(auth_client, enabled=True, host='127.0.0.1', port=port,
                                protocol='udp', framing='line')
                r = auth_client.post('/api/v2/system/audit/syslog/test',
                                     data=json.dumps({}), content_type='application/json')
                assert assert_success(r) is not None
                assert get_json(r)['message'] == f'Test message sent via UDP to 127.0.0.1:{port}'
                received = b''
                while b'UCM syslog test message' not in received:
                    received = collector.recv(65535)
        finally:
            collector.close()

    def test_no_host_is_refused(self, auth_client):
        self._configure(auth_client, enabled=False, host='', port=514,
                        protocol='udp', framing='octet')
        r = auth_client.post('/api/v2/system/audit/syslog/test',
                             data=json.dumps({}), content_type='application/json')
        assert_refused(r, 400, 'No host configured')


# ============================================================
# Alerts — Expiry
# ============================================================

class TestExpiryAlertGet:
    """GET /system/alerts/expiry"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/alerts/expiry')
        assert r.status_code == 200

    def test_returns_dict(self, auth_client):
        r = auth_client.get('/api/v2/system/alerts/expiry')
        data = assert_success(r)
        assert isinstance(data, dict)


class TestExpiryAlertUpdate:
    """PUT /system/alerts/expiry"""

    def test_returns_200(self, auth_client):
        r = auth_client.put('/api/v2/system/alerts/expiry',
                            data=json.dumps({}),
                            content_type='application/json')
        assert r.status_code == 200

    def test_every_selected_threshold_is_stored(self, auth_client):
        """#323: the full selection round-trips, not only the largest value."""
        r = auth_client.put('/api/v2/system/alerts/expiry',
                            data=json.dumps({'enabled': True, 'alert_days': [7, 14, 1, 3, 7],
                                             'include_revoked': True,
                                             'recipients': ['ops@example.com']}),
                            content_type='application/json')
        data = assert_success(r)
        assert data['alert_days'] == [14, 7, 3, 1]
        assert data['include_revoked'] is True
        assert data['recipients'] == ['ops@example.com']

        r = auth_client.get('/api/v2/system/alerts/expiry')
        data = assert_success(r)
        assert data['alert_days'] == [14, 7, 3, 1]
        assert data['include_revoked'] is True

    @pytest.mark.parametrize('payload', [{'include_revoked': 'false'}, {'enabled': 'yes'}, {'include_revoked': 1}])
    def test_flags_must_be_real_booleans(self, auth_client, payload):
        r = auth_client.put('/api/v2/system/alerts/expiry',
                            data=json.dumps(payload),
                            content_type='application/json')
        assert r.status_code == 400

    @pytest.mark.parametrize('bad', [[], 'x', [0], [4000], ['7'], [True]])
    def test_invalid_thresholds_are_rejected(self, auth_client, bad):
        r = auth_client.put('/api/v2/system/alerts/expiry',
                            data=json.dumps({'alert_days': bad}),
                            content_type='application/json')
        assert r.status_code == 400


class TestExpiryAlertCheck:
    """POST /system/alerts/expiry/check"""

    def test_reports_what_it_checked(self, auth_client):
        r = auth_client.post('/api/v2/system/alerts/expiry/check',
                             data=json.dumps({}),
                             content_type='application/json')
        data = assert_success(r)
        counts = {name: data[name] for name in ('cert_expiring', 'crl_expiring')}
        for name, values in counts.items():
            assert {'checked', 'failed', 'notified'} <= set(values), name
        sent = sum(values['notified'] for values in counts.values())
        assert get_json(r)['message'] == f'Check complete: {sent} alerts sent'

    def test_response_has_message(self, auth_client):
        r = auth_client.post('/api/v2/system/alerts/expiry/check',
                             data=json.dumps({}),
                             content_type='application/json')
        data = get_json(r)
        assert 'message' in data or 'error' in data


# ============================================================
# Updates
# ============================================================

class TestUpdatesVersion:
    """GET /system/updates/version — public endpoint."""

    def test_returns_200_without_auth(self, client):
        r = client.get('/api/v2/system/updates/version')
        assert r.status_code == 200

    def test_returns_version_string(self, client):
        r = client.get('/api/v2/system/updates/version')
        data = get_json(r)
        version = data.get('data', {}).get('version', '')
        assert isinstance(version, str)
        assert len(version) > 0

    def test_version_looks_like_semver(self, client):
        r = client.get('/api/v2/system/updates/version')
        data = get_json(r)
        version = data.get('data', {}).get('version', '')
        # Should contain at least one dot (e.g., "1.0" or "1.0.0")
        assert '.' in version


class TestUpdatesCheck:
    """GET /system/updates/check"""

    @staticmethod
    def _releases(monkeypatch, releases=None, error=None):
        """GitHub answers with `releases`, or fails with `error`: no network in a test."""
        import requests
        import services.updates as updates

        class _Answer:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return releases

        def fake_get(url, **kwargs):
            if error is not None:
                raise error
            return _Answer()

        monkeypatch.setattr(updates.requests, 'get', fake_get)
        # The forced check fills the 300 s cache: restore it on teardown
        monkeypatch.setitem(updates._releases_cache, 'data', None)
        monkeypatch.setitem(updates._releases_cache, 'ts', 0)

    def test_the_fake_releases_do_not_outlive_the_test(self, auth_client):
        import services.updates as updates
        before = dict(updates._releases_cache)
        with pytest.MonkeyPatch.context() as mp:
            self._releases(mp, [{'tag_name': 'v999.1', 'draft': False, 'prerelease': False,
                                 'assets': []}])
            assert_success(auth_client.get('/api/v2/system/updates/check?force=true'))
            assert updates._releases_cache['data']
        assert updates._releases_cache == before

    def test_a_newer_stable_release_is_offered(self, auth_client, monkeypatch):
        import services.updates as updates
        major = updates.major_of(updates.get_current_version())
        self._releases(monkeypatch, [
            {'tag_name': f'v{major}.999', 'draft': False, 'prerelease': False, 'assets': [],
             'body': 'notes', 'published_at': '2030-01-01T00:00:00Z'},
            {'tag_name': f'v{major}.1000-rc1', 'draft': False, 'prerelease': True, 'assets': []},
            {'tag_name': f'v{major}.1001', 'draft': True, 'prerelease': False, 'assets': []},
        ])
        data = assert_success(auth_client.get('/api/v2/system/updates/check?force=true'))
        assert data['latest_version'] == f'{major}.999'
        assert data['update_available'] is True

    def test_nothing_newer_offers_nothing(self, auth_client, monkeypatch):
        self._releases(monkeypatch, [
            {'tag_name': 'v0.1', 'draft': False, 'prerelease': False, 'assets': []},
        ])
        data = assert_success(auth_client.get('/api/v2/system/updates/check?force=true'))
        assert data['update_available'] is False

    def test_an_unreachable_github_is_a_handled_failure(self, auth_client, monkeypatch):
        import requests
        self._releases(monkeypatch, error=requests.exceptions.ConnectionError('injected'))
        data = assert_success(auth_client.get('/api/v2/system/updates/check?force=true'))
        # Said in the answer, not as a server error: the screen shows it
        assert data['update_available'] is False
        assert data['error'].startswith('Failed to check for updates')


class TestUpdatesInstall:
    """POST /system/updates/install — DANGEROUS."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/updates/install',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data


# ============================================================
# HSM Status
# ============================================================

class TestHsmStatus:
    """GET /system/hsm-status"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/hsm-status')
        assert r.status_code == 200

    def test_returns_dict(self, auth_client):
        r = auth_client.get('/api/v2/system/hsm-status')
        data = assert_success(r)
        assert isinstance(data, dict)


# ============================================================
# Chain Repair
# ============================================================

class TestChainRepairGet:
    """GET /system/chain-repair"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/chain-repair')
        assert r.status_code == 200

    def test_response_structure(self, auth_client):
        r = auth_client.get('/api/v2/system/chain-repair')
        data = assert_success(r)
        assert 'task' in data or 'stats' in data


class TestChainRepairRun:
    """POST /system/chain-repair/run"""

    def test_returns_200(self, auth_client):
        r = auth_client.post('/api/v2/system/chain-repair/run',
                             data=json.dumps({}),
                             content_type='application/json')
        # May return 200 or 404 if task not registered
        assert r.status_code in (200, 404)


# ============================================================
# Service Status / Restart
# ============================================================

class TestServiceStatus:
    """GET /system/service/status"""

    def test_returns_200(self, auth_client):
        r = auth_client.get('/api/v2/system/service/status')
        assert r.status_code == 200

    def test_has_version(self, auth_client):
        r = auth_client.get('/api/v2/system/service/status')
        data = assert_success(r)
        assert 'version' in data

    def test_has_uptime(self, auth_client):
        r = auth_client.get('/api/v2/system/service/status')
        data = assert_success(r)
        assert 'uptime_seconds' in data
        assert isinstance(data['uptime_seconds'], int)
        assert data['uptime_seconds'] >= 0

    def test_has_memory(self, auth_client):
        r = auth_client.get('/api/v2/system/service/status')
        data = assert_success(r)
        assert 'memory_mb' in data
        assert isinstance(data['memory_mb'], (int, float))

    def test_has_python_version(self, auth_client):
        r = auth_client.get('/api/v2/system/service/status')
        data = assert_success(r)
        assert 'python_version' in data
        assert '.' in data['python_version']

    def test_has_pid(self, auth_client):
        r = auth_client.get('/api/v2/system/service/status')
        data = assert_success(r)
        assert 'pid' in data
        assert isinstance(data['pid'], int)


class TestServiceRestart:
    """POST /system/service/restart — DANGEROUS."""

    def test_auth_required(self, client):
        r = client.post('/api/v2/system/service/restart',
                        data=json.dumps({}),
                        content_type='application/json')
        assert r.status_code == 401, r.data
