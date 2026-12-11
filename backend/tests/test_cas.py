"""
CA (Certificate Authority) API Tests — /api/v2/cas/*

Comprehensive tests for all CA management endpoints:
- List CAs (GET)
- Create CA — root & intermediate (POST)
- Import CA from PEM (POST)
- Get CA details (GET)
- Update CA metadata (PATCH)
- Delete CA (DELETE)
- Export all CAs / single CA (GET)
- List certificates under a CA (GET)
- Bulk delete / bulk export (POST)

Uses shared conftest fixtures: app, client, auth_client, create_ca, create_cert.
"""
import pytest
import json
import os
import sys
import base64
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import ExtensionOID
from tests.conftest import get_json, assert_success, assert_error, assert_refused

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates', 'drop_new_users')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CONTENT_JSON = 'application/json'

VALID_ROOT_CA = {
    'type': 'root',
    'commonName': 'Test Root CA',
    'organization': 'Test Org',
    'country': 'US',
    'state': 'CA',
    'locality': 'Test City',
    'keyAlgo': 'RSA',
    'keySize': 2048,
    'validityYears': 10,
    'hashAlgorithm': 'sha256',
}

def post_json(client, url, data):
    return client.post(url, data=json.dumps(data), content_type=CONTENT_JSON)


def _load_created_cert(data):
    pem = data.get('pem') or ''
    if not pem and data.get('crt'):
        pem = base64.b64decode(data['crt']).decode('utf-8')
    return x509.load_pem_x509_certificate(pem.encode(), default_backend())


def patch_json(client, url, data):
    return client.patch(url, data=json.dumps(data), content_type=CONTENT_JSON)


# ============================================================
# Auth Required — all endpoints must reject unauthenticated
# ============================================================

class TestAuthRequired:
    """All CA endpoints must return 401 without authentication."""

    def test_list_cas_requires_auth(self, client):
        response = client.get('/api/v2/cas')
        assert response.status_code == 401, response.data

    def test_create_ca_requires_auth(self, client):
        r = post_json(client, '/api/v2/cas', VALID_ROOT_CA)
        assert r.status_code == 401, r.data

    def test_import_ca_requires_auth(self, client):
        r = client.post('/api/v2/cas/import', content_type='multipart/form-data')
        assert r.status_code == 401, r.data

    def test_get_ca_requires_auth(self, client):
        response = client.get('/api/v2/cas/1')
        assert response.status_code == 401, response.data

    def test_update_ca_requires_auth(self, client):
        r = patch_json(client, '/api/v2/cas/1', {'name': 'x'})
        assert r.status_code == 401, r.data

    def test_delete_ca_requires_auth(self, client):
        response = client.delete('/api/v2/cas/1')
        assert response.status_code == 401, response.data

    def test_export_all_requires_auth(self, client):
        response = client.get('/api/v2/cas/export')
        assert response.status_code == 401, response.data

    def test_export_single_requires_auth(self, client):
        response = client.get('/api/v2/cas/1/export')
        assert response.status_code == 401, response.data

    def test_ca_certificates_requires_auth(self, client):
        response = client.get('/api/v2/cas/1/certificates')
        assert response.status_code == 401, response.data

    def test_bulk_delete_requires_auth(self, client):
        r = post_json(client, '/api/v2/cas/bulk/delete', {'ids': [1]})
        assert r.status_code == 401, r.data

    def test_bulk_export_requires_auth(self, client):
        r = post_json(client, '/api/v2/cas/bulk/export', {'ids': [1]})
        assert r.status_code == 401, r.data


# ============================================================
# Create CA
# ============================================================

class TestCreateCA:
    """POST /api/v2/cas"""

    def test_create_root_ca(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas', VALID_ROOT_CA)
        data = assert_success(r, status=201)
        assert data['id'] is not None
        assert 'Test Root CA' in (data.get('common_name') or data.get('descr', ''))

    def test_create_root_ca_returns_certificate(self, auth_client):
        payload = {**VALID_ROOT_CA, 'commonName': 'CA With Cert Check'}
        r = post_json(auth_client, '/api/v2/cas', payload)
        data = assert_success(r, status=201)
        assert data.get('pem') and 'BEGIN CERTIFICATE' in data['pem']

    def test_create_ca_missing_common_name(self, auth_client):
        payload = {**VALID_ROOT_CA}
        del payload['commonName']
        r = post_json(auth_client, '/api/v2/cas', payload)
        assert_error(r, 400)

    def test_create_ca_empty_common_name(self, auth_client):
        payload = {**VALID_ROOT_CA, 'commonName': ''}
        r = post_json(auth_client, '/api/v2/cas', payload)
        assert_error(r, 400)

    def test_create_ca_empty_body(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas', {})
        assert_error(r, 400)

    def test_create_intermediate_ca(self, auth_client, create_ca):
        root = create_ca(cn='Intermediate Test Root')
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'Test Intermediate CA',
            'parentCAId': root['id'],
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        data = assert_success(r, status=201)
        assert data['id'] is not None

    def test_intermediate_valid_to_clamped_to_parent(self, auth_client, create_ca):
        root = create_ca(cn='Clamp Root', validityYears=5)
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'Clamp Intermediate',
            'parentCAId': root['id'],
            'validityYears': 20,
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        inter = assert_success(r, status=201)
        root_detail = assert_success(auth_client.get(f'/api/v2/cas/{root["id"]}'))
        inter_detail = assert_success(auth_client.get(f'/api/v2/cas/{inter["id"]}'))
        assert inter_detail['valid_to'] <= root_detail['valid_to']

    def test_create_intermediate_ca_invalid_parent(self, auth_client):
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'Orphan Intermediate',
            'parentCAId': 999999,
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        assert_error(r, 400)

    def test_create_ca_with_ecdsa(self, auth_client):
        payload = {
            **VALID_ROOT_CA,
            'commonName': 'ECDSA Root CA',
            'keyAlgo': 'ECDSA',
            'keySize': 'prime256v1',
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        data = assert_success(r, status=201)
        assert data['id'] is not None

    def test_create_root_ca_ec_p384_uses_sha384_and_rfc_key_usage(self, auth_client):
        payload = {
            **VALID_ROOT_CA,
            'commonName': 'RFC Root P384',
            'keyAlgo': 'ECDSA',
            'keySize': 'secp384r1',
            'hashAlgorithm': 'auto',
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        data = assert_success(r, status=201)
        cert = _load_created_cert(data)
        assert 'SHA384' in cert.signature_algorithm_oid._name.upper()
        ku = cert.extensions.get_extension_for_oid(ExtensionOID.KEY_USAGE).value
        assert ku.key_cert_sign and ku.crl_sign
        assert not ku.digital_signature
        with pytest.raises(x509.ExtensionNotFound):
            cert.extensions.get_extension_for_oid(ExtensionOID.EXTENDED_KEY_USAGE)

    def test_create_intermediate_ca_le_style_profile(self, auth_client, create_ca):
        root = create_ca(cn='Parent For LE Profile')
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'LE Style Intermediate',
            'parentCAId': root['id'],
            'keyAlgo': 'ECDSA',
            'keySize': 'secp384r1',
            'hashAlgorithm': 'sha384',
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        data = assert_success(r, status=201)
        cert = _load_created_cert(data)
        assert 'SHA384' in cert.signature_algorithm_oid._name.upper()
        ku = cert.extensions.get_extension_for_oid(ExtensionOID.KEY_USAGE).value
        assert ku.digital_signature and ku.key_cert_sign and ku.crl_sign
        # No EKU by default: an EKU on an issuing CA would constrain (EKU chaining)
        # every leaf it can sign. Callers opt in via extendedKeyUsage.
        with pytest.raises(x509.ExtensionNotFound):
            cert.extensions.get_extension_for_oid(ExtensionOID.EXTENDED_KEY_USAGE)

    def test_create_intermediate_ca_with_explicit_eku(self, auth_client, create_ca):
        root = create_ca(cn='Parent For EKU Opt-In')
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'EKU Opt-In Intermediate',
            'parentCAId': root['id'],
            'extendedKeyUsage': ['serverAuth'],
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        data = assert_success(r, status=201)
        cert = _load_created_cert(data)
        eku = cert.extensions.get_extension_for_oid(ExtensionOID.EXTENDED_KEY_USAGE).value
        assert x509.oid.ExtendedKeyUsageOID.SERVER_AUTH in eku

    def test_create_ca_rejects_invalid_key_usage(self, auth_client):
        payload = {
            **VALID_ROOT_CA,
            'commonName': 'Bad KU Root',
            'keyUsage': ['digitalSignature'],
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        assert_error(r, 400)


# ============================================================
# List CAs
# ============================================================

class TestListCAs:
    """GET /api/v2/cas"""

    def test_list_cas_returns_array(self, auth_client, create_ca):
        create_ca(cn='Listed CA')
        r = auth_client.get('/api/v2/cas')
        data = assert_success(r)
        assert isinstance(data, list)
        assert len(data) >= 1

    def test_list_cas_contains_cert_count(self, auth_client, create_ca):
        create_ca(cn='Counted CA')
        r = auth_client.get('/api/v2/cas')
        data = assert_success(r)
        for ca in data:
            assert 'certs' in ca

    def test_list_cas_pagination(self, auth_client, create_ca):
        r = auth_client.get('/api/v2/cas?page=1&per_page=2')
        body = get_json(r)
        assert r.status_code == 200
        meta = body.get('meta', {})
        assert 'total' in meta
        assert 'page' in meta

    def test_list_cas_search_filter(self, auth_client, create_ca):
        create_ca(cn='UniqueSearchableName')
        r = auth_client.get('/api/v2/cas?search=UniqueSearchableName')
        data = assert_success(r)
        assert any('UniqueSearchableName' in (c.get('common_name') or c.get('descr', ''))
                    for c in data)

    def test_list_cas_page_beyond_results(self, auth_client):
        r = auth_client.get('/api/v2/cas?page=9999&per_page=20')
        data = assert_success(r)
        assert isinstance(data, list)
        assert len(data) == 0


# ============================================================
# Get CA
# ============================================================

class TestGetCA:
    """GET /api/v2/cas/<id>"""

    def test_get_ca_by_id(self, auth_client, create_ca):
        ca = create_ca(cn='GetMe CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}')
        data = assert_success(r)
        assert data['id'] == ca['id']

    def test_get_ca_includes_details(self, auth_client, create_ca):
        ca = create_ca(cn='Detailed CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}')
        data = assert_success(r)
        assert 'certs' in data

    def test_get_ca_includes_x509_serial_and_fingerprints(self, auth_client, create_ca):
        ca = create_ca(cn='SerialFingerprint CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}')
        data = assert_success(r)
        serial = data.get('serial_number', '')
        assert serial
        assert ':' in serial
        assert serial not in ('0', '1')
        assert data.get('thumbprint_sha256')
        assert data.get('thumbprint_sha1')
        assert data.get('fingerprint') == data.get('thumbprint_sha256')

    def test_get_ca_not_found(self, auth_client):
        r = auth_client.get('/api/v2/cas/999999')
        assert_error(r, 404)


# ============================================================
# Update CA
# ============================================================

class TestUpdateCA:
    """PATCH /api/v2/cas/<id>"""

    def test_update_ca_name(self, auth_client, create_ca):
        ca = create_ca(cn='BeforeUpdate CA')
        r = patch_json(auth_client, f'/api/v2/cas/{ca["id"]}', {'name': 'AfterUpdate CA'})
        data = assert_success(r)
        assert data.get('descr') == 'AfterUpdate CA' or data.get('name') == 'AfterUpdate CA'

    def test_update_ca_ocsp_settings(self, auth_client, create_ca):
        ca = create_ca(cn='OCSP Update CA')
        r = patch_json(auth_client, f'/api/v2/cas/{ca["id"]}', {
            'ocsp_enabled': True,
            'ocsp_url': 'http://ocsp.test.local',
        })
        assert_success(r)

    def test_update_ca_cdp_settings(self, auth_client, create_ca):
        ca = create_ca(cn='CDP Update CA')
        r = patch_json(auth_client, f'/api/v2/cas/{ca["id"]}', {
            'cdp_enabled': True,
            'cdp_url': 'http://crl.test.local/crl.pem',
        })
        assert_success(r)

    def test_update_ca_active_status(self, auth_client, create_ca):
        ca = create_ca(cn='Active Toggle CA')
        r = patch_json(auth_client, f'/api/v2/cas/{ca["id"]}', {'is_active': False})
        assert_success(r)

    def test_update_ca_not_found(self, auth_client):
        r = patch_json(auth_client, '/api/v2/cas/999999', {'name': 'Ghost'})
        assert_error(r, 404)

    def test_update_ca_empty_body(self, auth_client, create_ca):
        ca = create_ca(cn='EmptyUpdate CA')
        r = patch_json(auth_client, f'/api/v2/cas/{ca["id"]}', {})
        assert_success(r)


# ============================================================
# Delete CA
# ============================================================

class TestDeleteCA:
    """DELETE /api/v2/cas/<id>"""

    def test_delete_ca(self, auth_client, create_ca):
        ca = create_ca(cn='DeleteMe CA')
        r = auth_client.delete(f'/api/v2/cas/{ca["id"]}')
        assert r.status_code in (200, 204)

    def test_delete_ca_is_gone(self, auth_client, create_ca):
        ca = create_ca(cn='GoneAfterDelete CA')
        auth_client.delete(f'/api/v2/cas/{ca["id"]}')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}')
        assert_error(r, 404)

    def test_delete_ca_not_found(self, auth_client):
        r = auth_client.delete('/api/v2/cas/999999')
        assert_error(r, 404)

    def test_no_deletion_is_recorded_until_it_has_happened(
            self, app, auth_client, create_ca, monkeypatch):
        """The audit entry describes the deletion; it must not precede it.

        `AuditService.log_action` commits the session it is given. Written
        before the row was removed, the entry saying the authority had been
        deleted was durable while the deletion itself was not, and a failure
        after it left an audit trail asserting something the database
        contradicts. The files on disk are unlinked by then either way, so the
        trail is the only place left that could say what happened.
        """
        from models import db, AuditLog

        ca = create_ca(cn='DeleteFailsAfterAudit CA')

        def _refuse(_obj):
            raise RuntimeError('delete refused')

        monkeypatch.setattr(db.session, 'delete', _refuse, raising=False)
        r = auth_client.delete(f'/api/v2/cas/{ca["id"]}')
        monkeypatch.undo()

        assert r.status_code == 500, (
            f'the deletion was supposed to fail here: {r.status_code}')
        assert_success(auth_client.get(f'/api/v2/cas/{ca["id"]}'))
        with app.app_context():
            # By name, not by id: the suite shares one database and the
            # backend hands out freed row ids again, so every earlier
            # deletion in this class answers to the same resource_id.
            recorded = [e.details for e in AuditLog.query.filter_by(
                action='ca_deleted',
                resource_name='DeleteFailsAfterAudit CA').all()]
        assert recorded == [], (
            'the trail says the authority was deleted and it is still there: '
            f'{recorded}')


# ============================================================
# Export — All CAs
# ============================================================

class TestExportAllCAs:
    """GET /api/v2/cas/export"""

    def test_export_all_pem(self, auth_client, create_ca):
        create_ca(cn='ExportAll PEM CA')
        r = auth_client.get('/api/v2/cas/export?format=pem')
        assert r.status_code == 200
        assert b'BEGIN CERTIFICATE' in r.data

    def test_export_all_default_format_is_pem(self, auth_client, create_ca):
        create_ca(cn='ExportAll Default CA')
        r = auth_client.get('/api/v2/cas/export')
        assert r.status_code == 200
        assert b'BEGIN CERTIFICATE' in r.data

    def test_export_all_unsupported_format(self, auth_client, create_ca):
        create_ca(cn='ExportAll BadFormat CA')
        r = auth_client.get('/api/v2/cas/export?format=der')
        assert_error(r, 400)


# ============================================================
# Export — Single CA
# ============================================================

class TestExportSingleCA:
    """GET /api/v2/cas/<id>/export"""

    def test_export_pem(self, auth_client, create_ca):
        ca = create_ca(cn='ExportPEM CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=pem')
        assert r.status_code == 200
        assert b'BEGIN CERTIFICATE' in r.data

    def test_export_der(self, auth_client, create_ca):
        ca = create_ca(cn='ExportDER CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=der')
        assert r.status_code == 200
        assert len(r.data) > 0

    def test_export_pkcs12_requires_password(self, auth_client, create_ca):
        ca = create_ca(cn='ExportPKCS12 NoPW CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=pkcs12')
        assert_error(r, 400)

    def test_export_not_found(self, auth_client):
        r = auth_client.get('/api/v2/cas/999999/export?format=pem')
        assert_error(r, 404)

    def test_export_unsupported_format(self, auth_client, create_ca):
        ca = create_ca(cn='ExportBadFmt CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=xml')
        assert_error(r, 400)

    def test_export_pem_with_chain(self, auth_client, create_ca):
        root = create_ca(cn='ChainExport Root')
        inter_payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'ChainExport Intermediate',
            'parentCAId': root['id'],
        }
        r = post_json(auth_client, '/api/v2/cas', inter_payload)
        inter = assert_success(r, status=201)
        r = auth_client.get(
            f'/api/v2/cas/{inter["id"]}/export?format=pem&include_chain=true'
        )
        assert r.status_code == 200
        # Chain should contain at least 2 certificates
        cert_count = r.data.count(b'BEGIN CERTIFICATE')
        assert cert_count >= 2


class TestCAExportQueryStringSecrets:
    """Passwords and key-bearing formats are refused on GET, accepted on POST."""

    @staticmethod
    def _operator(app, create_user):
        create_user(username='op_ca_qs_probe', role='operator')
        c = app.test_client()
        r = c.post('/api/v2/auth/login',
                   data=json.dumps({'username': 'op_ca_qs_probe', 'password': 'TestPass123!'}),
                   content_type=CONTENT_JSON)
        assert r.status_code == 200
        return c

    def test_get_with_password_is_refused_and_logged_without_secret(
            self, auth_client, create_ca, caplog):
        ca = create_ca(cn='QS Password CA')
        with caplog.at_level('WARNING'):
            r = auth_client.get(
                f'/api/v2/cas/{ca["id"]}/export?format=pkcs12&password=Sup3rSecretPw')
        assert_error(r, 400)
        assert b'PRIVATE KEY' not in r.data and b'PKCS' not in r.data
        assert 'POST' in get_json(r).get('message', '')
        records = [x for x in caplog.records if x.levelname == 'WARNING'
                   and str(ca['id']) in x.getMessage()]
        assert records
        assert all('Sup3rSecretPw' not in x.getMessage() for x in caplog.records)

    def test_get_password_on_pem_is_refused(self, auth_client, create_ca):
        ca = create_ca(cn='QS Pem Password CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=pem&password=x')
        assert_error(r, 400)

    @pytest.mark.parametrize('query', [
        'format=pkcs12', 'format=p12', 'format=pfx', 'format=jks', 'format=key',
        'format=pem&include_key=true',
    ])
    def test_get_key_format_without_password_is_refused_unlogged(
            self, auth_client, create_ca, caplog, query):
        ca = create_ca(cn='QS Key Format CA')
        with caplog.at_level('WARNING'):
            r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?{query}')
        assert_error(r, 400)
        assert not [x for x in caplog.records if x.levelname == 'WARNING'
                    and 'query string' in x.getMessage()]

    def test_refusal_precedes_permission_check(self, app, create_user, create_ca):
        op = self._operator(app, create_user)
        ca = create_ca(cn='QS Operator CA')
        r = op.get(f'/api/v2/cas/{ca["id"]}/export?format=pkcs12')
        assert r.status_code == 400
        # Same caller on POST still meets the permission check
        r = op.post(f'/api/v2/cas/{ca["id"]}/export',
                    data=json.dumps({'format': 'pkcs12', 'password': 'ExportPass123!'}),
                    content_type=CONTENT_JSON)
        assert r.status_code == 403

    def test_post_pkcs12_with_json_password_is_accepted(self, auth_client, create_ca):
        ca = create_ca(cn='QS Post CA')
        r = post_json(auth_client, f'/api/v2/cas/{ca["id"]}/export',
                      {'format': 'pkcs12', 'password': 'ExportPass123!'})
        assert r.status_code == 200
        from cryptography.hazmat.primitives.serialization import pkcs12
        key, cert, _ = pkcs12.load_key_and_certificates(r.data, b'ExportPass123!')
        assert key is not None and cert is not None

    def test_get_pem_without_secrets_still_works(self, auth_client, create_ca):
        ca = create_ca(cn='QS Plain CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=pem')
        assert r.status_code == 200
        assert b'BEGIN CERTIFICATE' in r.data


# ============================================================
# include_chain flag — must be honored across formats (PR #100)
# ============================================================

class TestCAExportIncludeChainFlag:
    """
    Regression tests for PR #100: CA exports in PKCS12/PFX format must
    honor the include_chain flag. Before the fix:
      - PKCS12: chain was unconditionally embedded (caref check only)
      - PFX:    chain was hardcoded to None (never embedded, even if requested)

    These tests build a Root -> Intermediate chain and verify the
    intermediate's PKCS12/PFX export reflects the include_chain flag.
    """

    @staticmethod
    def _count_p12_chain(data, password='testpass123'):
        from cryptography.hazmat.primitives.serialization import pkcs12
        _key, _cert, additional = pkcs12.load_key_and_certificates(
            data, password.encode()
        )
        return len(additional or [])

    @staticmethod
    def _make_intermediate(auth_client, create_ca, cn):
        root = create_ca(cn=f'{cn} Root')
        inter_payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': f'{cn} Intermediate',
            'parentCAId': root['id'],
        }
        r = post_json(auth_client, '/api/v2/cas', inter_payload)
        return assert_success(r, status=201)

    def test_pkcs12_without_include_chain_excludes_chain(self, auth_client, create_ca):
        inter = self._make_intermediate(auth_client, create_ca, 'CA-P12-NoChain')
        r = auth_client.post(
            f'/api/v2/cas/{inter["id"]}/export',
            json={'format': 'pkcs12', 'password': 'testpass123', 'include_chain': False},
        )
        assert r.status_code == 200
        assert self._count_p12_chain(r.data) == 0

    def test_pkcs12_with_include_chain_embeds_chain(self, auth_client, create_ca):
        inter = self._make_intermediate(auth_client, create_ca, 'CA-P12-Chain')
        r = auth_client.post(
            f'/api/v2/cas/{inter["id"]}/export',
            json={'format': 'pkcs12', 'password': 'testpass123', 'include_chain': True},
        )
        assert r.status_code == 200
        assert self._count_p12_chain(r.data) >= 1

    def test_pfx_without_include_chain_excludes_chain(self, auth_client, create_ca):
        inter = self._make_intermediate(auth_client, create_ca, 'CA-PFX-NoChain')
        r = auth_client.post(
            f'/api/v2/cas/{inter["id"]}/export',
            json={'format': 'pfx', 'password': 'testpass123', 'include_chain': False},
        )
        assert r.status_code == 200
        assert self._count_p12_chain(r.data) == 0

    def test_pfx_with_include_chain_embeds_chain(self, auth_client, create_ca):
        # Pre-PR #100, PFX hardcoded cas=None — this assertion was impossible.
        inter = self._make_intermediate(auth_client, create_ca, 'CA-PFX-Chain')
        r = auth_client.post(
            f'/api/v2/cas/{inter["id"]}/export',
            json={'format': 'pfx', 'password': 'testpass123', 'include_chain': True},
        )
        assert r.status_code == 200
        assert self._count_p12_chain(r.data) >= 1

    def test_pem_without_include_chain_returns_single_cert(self, auth_client, create_ca):
        inter = self._make_intermediate(auth_client, create_ca, 'CA-PEM-NoChain')
        r = auth_client.get(
            f'/api/v2/cas/{inter["id"]}/export?format=pem&include_chain=false'
        )
        assert r.status_code == 200
        assert r.data.count(b'BEGIN CERTIFICATE') == 1


# ============================================================
# CA Certificates
# ============================================================

class TestCACertificates:
    """GET /api/v2/cas/<id>/certificates"""

    def test_list_certificates_empty(self, auth_client, create_ca):
        ca = create_ca(cn='NoCerts CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/certificates')
        data = assert_success(r)
        assert isinstance(data, list)

    def test_list_certificates_with_cert(self, auth_client, create_ca, create_cert):
        ca = create_ca(cn='WithCert CA')
        create_cert(cn='child.example.com', ca_id=ca['id'])
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/certificates')
        data = assert_success(r)
        assert len(data) >= 1

    def test_list_certificates_ca_not_found(self, auth_client):
        r = auth_client.get('/api/v2/cas/999999/certificates')
        assert_error(r, 404)

    def test_list_certificates_pagination(self, auth_client, create_ca):
        ca = create_ca(cn='PaginatedCerts CA')
        r = auth_client.get(f'/api/v2/cas/{ca["id"]}/certificates?page=1&per_page=5')
        body = get_json(r)
        assert r.status_code == 200
        meta = body.get('meta', {})
        assert 'total' in meta


# ============================================================
# Import CA
# ============================================================

class TestImportCA:
    """POST /api/v2/cas/import"""

    def test_import_no_file_or_pem(self, auth_client):
        r = auth_client.post('/api/v2/cas/import',
                             content_type='multipart/form-data',
                             data={})
        assert_error(r, 400)

    def test_import_invalid_pem(self, auth_client):
        r = auth_client.post('/api/v2/cas/import',
                             content_type='multipart/form-data',
                             data={'pem_content': 'not-a-valid-pem'})
        assert_refused(r, 400, 'Invalid CA data')

    def test_import_valid_ca_pem(self, auth_client, create_ca):
        """Export a CA in PEM then re-import it."""
        ca = create_ca(cn='ImportRoundtrip CA')
        export_r = auth_client.get(f'/api/v2/cas/{ca["id"]}/export?format=pem')
        assert export_r.status_code == 200
        pem = export_r.data.decode('utf-8')
        r = auth_client.post('/api/v2/cas/import',
                             content_type='multipart/form-data',
                             data={'pem_content': pem, 'name': 'Re-Imported CA'})
        # Should succeed (201) or update existing (200)
        assert r.status_code in (200, 201)


# ============================================================
# Bulk Delete
# ============================================================

class TestBulkDelete:
    """POST /api/v2/cas/bulk/delete"""

    def test_bulk_delete(self, auth_client, create_ca):
        ca1 = create_ca(cn='BulkDel 1')
        ca2 = create_ca(cn='BulkDel 2')
        r = post_json(auth_client, '/api/v2/cas/bulk/delete',
                       {'ids': [ca1['id'], ca2['id']]})
        data = assert_success(r)
        assert len(data['success']) == 2

    def test_bulk_delete_missing_ids(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas/bulk/delete', {})
        assert_error(r, 400)

    def test_bulk_delete_empty_ids(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas/bulk/delete', {'ids': []})
        assert_error(r, 400)

    def test_bulk_delete_nonexistent(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas/bulk/delete',
                       {'ids': [999998, 999999]})
        data = assert_success(r)
        assert len(data['failed']) == 2

    def test_bulk_delete_mixed(self, auth_client, create_ca):
        ca = create_ca(cn='BulkDel Mixed')
        r = post_json(auth_client, '/api/v2/cas/bulk/delete',
                       {'ids': [ca['id'], 999999]})
        data = assert_success(r)
        assert len(data['success']) == 1
        assert len(data['failed']) == 1


# ============================================================
# Bulk Export
# ============================================================

class TestBulkExport:
    """POST /api/v2/cas/bulk/export"""

    def test_bulk_export_pem(self, auth_client, create_ca):
        ca1 = create_ca(cn='BulkExp 1')
        ca2 = create_ca(cn='BulkExp 2')
        r = post_json(auth_client, '/api/v2/cas/bulk/export',
                       {'ids': [ca1['id'], ca2['id']], 'format': 'pem'})
        assert r.status_code == 200
        cert_count = r.data.count(b'BEGIN CERTIFICATE')
        assert cert_count >= 2

    def test_bulk_export_missing_ids(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas/bulk/export', {})
        assert_error(r, 400)

    def test_bulk_export_nonexistent_ids(self, auth_client):
        r = post_json(auth_client, '/api/v2/cas/bulk/export',
                       {'ids': [999998, 999999], 'format': 'pem'})
        assert_error(r, 404)

    def test_bulk_export_unsupported_format(self, auth_client, create_ca):
        ca = create_ca(cn='BulkExp BadFmt')
        r = post_json(auth_client, '/api/v2/cas/bulk/export',
                       {'ids': [ca['id']], 'format': 'der'})
        assert_error(r, 400)

    def test_bulk_export_default_pem(self, auth_client, create_ca):
        ca = create_ca(cn='BulkExp Default')
        r = post_json(auth_client, '/api/v2/cas/bulk/export',
                       {'ids': [ca['id']]})
        assert r.status_code == 200
        assert b'BEGIN CERTIFICATE' in r.data


# ============================================================
# Intermediate CA Chain
# ============================================================

class TestIntermediateChain:
    """Create root → intermediate → verify hierarchy."""

    def test_intermediate_linked_to_root(self, auth_client, create_ca):
        root = create_ca(cn='Hierarchy Root')
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'Hierarchy Intermediate',
            'parentCAId': root['id'],
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        inter = assert_success(r, status=201)
        # Fetch intermediate and verify it references parent
        r2 = auth_client.get(f'/api/v2/cas/{inter["id"]}')
        inter_data = assert_success(r2)
        assert inter_data.get('caref') or inter_data.get('parent_id') or inter_data.get('issuer')

    def test_export_intermediate_with_full_chain(self, auth_client, create_ca):
        root = create_ca(cn='FullChain Root')
        payload = {
            **VALID_ROOT_CA,
            'type': 'intermediate',
            'commonName': 'FullChain Intermediate',
            'parentCAId': root['id'],
        }
        r = post_json(auth_client, '/api/v2/cas', payload)
        inter = assert_success(r, status=201)
        r2 = auth_client.get(
            f'/api/v2/cas/{inter["id"]}/export?format=pem&include_chain=true'
        )
        assert r2.status_code == 200
        assert r2.data.count(b'BEGIN CERTIFICATE') >= 2


# ============================================================
# CA Offline
# ============================================================

class TestCAOffline:
    """CA offline/restore endpoint tests — real password-based encryption."""

    GOOD_PWD = 'OfflineP@ss2026!'
    WEAK_PWD = 'short'

    def test_take_ca_offline_password_protected(self, auth_client, create_ca):
        ca = create_ca()
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
            'mode': 'password_protected',
        })
        assert r.status_code == 200, r.data
        data = get_json(r)
        assert data['data']['offline'] is True
        assert data['data']['offline_mode'] == 'password_protected'
        assert data['data']['offline_label'] == 'Offline'

    def test_take_ca_offline_rejects_weak_password(self, auth_client, create_ca):
        ca = create_ca()
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.WEAK_PWD,
            'mode': 'password_protected',
        })
        assert r.status_code == 400
        assert b'complexity' in r.data.lower() or b'characters' in r.data.lower()

    def test_take_ca_offline_rejects_missing_password(self, auth_client, create_ca):
        ca = create_ca()
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'mode': 'password_protected',
        })
        assert r.status_code == 400

    def test_take_ca_offline_file_exported_returns_file_and_clears_db_key(
        self, auth_client, create_ca
    ):
        from models import CA
        ca = create_ca()
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
            'mode': 'file_exported',
        })
        assert r.status_code == 200
        assert b'BEGIN ENCRYPTED PRIVATE KEY' in r.data
        assert r.headers.get('Content-Disposition', '').startswith('attachment')
        # Key removed from DB — verify via the API (single-row read)
        info = auth_client.get(f'/api/v2/cas/{ca["id"]}')
        info_data = get_json(info)['data']
        assert info_data['offline'] is True
        assert info_data['offline_mode'] == 'file_exported'
        assert not info_data.get('prv')

    def test_take_ca_offline_twice_rejected(self, auth_client, create_ca):
        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })
        assert r.status_code == 409

    def test_restore_ca_password_protected_round_trip(self, auth_client, create_ca):
        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/restore', json={
            'password': self.GOOD_PWD,
        })
        assert r.status_code == 200, r.data
        d = get_json(r)
        assert d['data']['offline'] is False
        assert d['data']['offline_mode'] is None

    def test_restore_ca_wrong_password_rejected(self, auth_client, create_ca):
        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/restore', json={
            'password': 'WrongP@ssword2026!',
        })
        assert r.status_code == 401, r.data

    def test_restore_ca_without_password_rejected(self, auth_client, create_ca):
        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/restore', json={})
        assert r.status_code == 400

    def test_restore_ca_file_exported_round_trip(self, auth_client, create_ca):
        ca = create_ca()
        export = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
            'mode': 'file_exported',
        })
        assert export.status_code == 200
        encrypted_pem = export.data
        # Restore via multipart
        from io import BytesIO
        r = auth_client.post(
            f'/api/v2/cas/{ca["id"]}/restore',
            data={
                'password': self.GOOD_PWD,
                'key_file': (BytesIO(encrypted_pem), 'ca-offline.key'),
            },
            content_type='multipart/form-data',
        )
        assert r.status_code == 200, r.data
        assert get_json(r)['data']['offline'] is False

    def test_restore_file_exported_wrong_password_rejected(self, auth_client, create_ca):
        ca = create_ca()
        export = auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
            'mode': 'file_exported',
        })
        from io import BytesIO
        r = auth_client.post(
            f'/api/v2/cas/{ca["id"]}/restore',
            data={
                'password': 'WrongP@ssword2026!',
                'key_file': (BytesIO(export.data), 'ca-offline.key'),
            },
            content_type='multipart/form-data',
        )
        assert r.status_code == 401, r.data

    def test_restore_file_exported_missing_file_rejected(self, auth_client, create_ca):
        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
            'mode': 'file_exported',
        })
        r = auth_client.post(f'/api/v2/cas/{ca["id"]}/restore', json={
            'password': self.GOOD_PWD,
        })
        # No file uploaded; backend reports either 400 (missing file) or 409
        # (no in-DB key for password_protected fallback). Either is correct.
        assert r.status_code in (400, 409)

    def test_update_ca_cannot_mutate_offline_fields(self, auth_client, create_ca):
        """Backdoor closed: PUT /cas/<id> ignores offline/offline_mode/offline_reason."""
        ca = create_ca()
        r = auth_client.patch(f'/api/v2/cas/{ca["id"]}', json={
            'offline': True,
            'offline_mode': 'password_protected',
            'offline_reason': 'sneaky',
        })
        assert r.status_code == 200
        d = get_json(r)
        assert d['data']['offline'] is False
        assert d['data']['offline_mode'] is None

    def test_sign_csr_blocked_when_offline(self, auth_client, create_ca):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        csr = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([
                   x509.NameAttribute(NameOID.COMMON_NAME, 'test.example.com'),
                   x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'Test'),
               ]))
               .sign(private_key, hashes.SHA256()))
        csr_pem = csr.public_bytes(serialization.Encoding.PEM).decode()

        upload_r = auth_client.post('/api/v2/csrs/upload', json={
            'pem': csr_pem, 'name': 'test CSR',
        })
        assert upload_r.status_code in (200, 201), f'Upload CSR failed ({upload_r.status_code})'
        csr_id = json.loads(upload_r.data)['data']['id']

        r = auth_client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': ca['id']})
        assert r.status_code == 400
        assert 'offline' in r.data.decode('utf-8', errors='replace').lower()

    def test_ca_list_shows_offline_label(self, auth_client, create_ca):
        ca = create_ca()
        auth_client.post(f'/api/v2/cas/{ca["id"]}/offline', json={
            'password': self.GOOD_PWD,
        })
        r = auth_client.get('/api/v2/cas')
        items = json.loads(r.data)['data']
        found = [c for c in items if c['id'] == ca['id']]
        assert len(found) == 1
        assert found[0]['offline'] is True
        assert found[0]['offline_label'] == 'Offline'


# ============================================================
# Viewer Role — read-only access
# ============================================================

class TestViewerPermissions:
    """Viewer role can read but not write/delete CAs."""

    def test_viewer_can_list_cas(self, viewer_client):
        r = viewer_client.get('/api/v2/cas')
        assert r.status_code == 200

    def test_viewer_cannot_create_ca(self, viewer_client):
        r = post_json(viewer_client, '/api/v2/cas', VALID_ROOT_CA)
        assert r.status_code in (401, 403)

    def test_viewer_cannot_delete_ca(self, viewer_client):
        r = viewer_client.delete('/api/v2/cas/1')
        assert r.status_code in (401, 403)


class TestCaValidityDays:
    """A CA can last any number of days, not only whole years (#378)."""

    def _create(self, auth_client, **extra):
        suffix = '-'.join(str(v) for v in extra.values()).replace('.', '_')
        payload = {**VALID_ROOT_CA, 'commonName': f'Days CA {suffix}', **extra}
        return post_json(auth_client, '/api/v2/cas', payload)

    def _lifetime_days(self, data):
        cert = _load_created_cert(data)
        return (cert.not_valid_after_utc - cert.not_valid_before_utc).total_seconds() / 86400

    def test_validity_days_sets_the_lifetime(self, auth_client):
        data = assert_success(self._create(auth_client, validityDays=400), status=201)
        assert 400 <= self._lifetime_days(data) < 400.1
        auth_client.delete(f"/api/v2/cas/{data['id']}")

    def test_validity_days_wins_over_years(self, auth_client):
        data = assert_success(self._create(auth_client, validityDays=90, validityYears=10), status=201)
        assert self._lifetime_days(data) < 90.1
        auth_client.delete(f"/api/v2/cas/{data['id']}")

    @pytest.mark.parametrize('bad', [0, -1, 10 ** 7, 'abc', True, 2.5])
    def test_out_of_bounds_days_are_refused(self, auth_client, bad):
        r = self._create(auth_client, validityDays=bad)
        assert_error(r, 400)
        assert 'validityDays' in r.get_json()['message']

    def test_intermediate_days_below_the_parent_are_kept(self, auth_client, create_ca):
        root = create_ca(cn='Days Keep Root', validityYears=2)
        r = post_json(auth_client, '/api/v2/cas', {
            **VALID_ROOT_CA, 'type': 'intermediate', 'commonName': 'Days Keep Intermediate',
            'parentCAId': root['id'], 'validityDays': 400,
        })
        assert 400 <= self._lifetime_days(assert_success(r, status=201)) < 400.1

    def test_intermediate_days_clamped_to_parent(self, auth_client, create_ca):
        root = create_ca(cn='Days Clamp Root', validityYears=1)
        r = post_json(auth_client, '/api/v2/cas', {
            **VALID_ROOT_CA, 'type': 'intermediate', 'commonName': 'Days Clamp Intermediate',
            'parentCAId': root['id'], 'validityDays': 1000,
        })
        inter = assert_success(r, status=201)
        root_detail = assert_success(auth_client.get(f'/api/v2/cas/{root["id"]}'))
        inter_detail = assert_success(auth_client.get(f'/api/v2/cas/{inter["id"]}'))
        assert inter_detail['valid_to'] <= root_detail['valid_to']

    @pytest.mark.parametrize('bad', [True, 2.5])
    def test_validity_years_refuses_a_boolean_or_a_fraction(self, auth_client, bad):
        assert_error(self._create(auth_client, validityYears=bad), 400)
