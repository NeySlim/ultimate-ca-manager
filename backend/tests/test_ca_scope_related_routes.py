"""A route acting on a certificate of the caller's scope names its related one only to who may
read it (#464): revoke, unhold, the pending requests, signing, a key upload."""
import pytest

from models import Certificate
from tests.ca_scope_scene import _ok, issue, new_csr, scene  # noqa: F401 (fixture)


def _pair_with_cert2(app, scene, row_id):  # noqa: F811
    from models import db
    with app.app_context():
        db.session.get(Certificate, row_id).related_certificate_id = scene.cert2
        db.session.commit()


@pytest.fixture
def paired(app, scene, auth_client):  # noqa: F811
    """A certificate of AC1 that names AC2's certificate as its related one."""
    cert_id = issue(auth_client, scene.ca1, 'scope-related-route.example.test')
    _pair_with_cert2(app, scene, cert_id)
    return cert_id


def test_revoke_and_unhold_name_an_unreadable_partner_to_nobody(scene, paired):  # noqa: F811
    client = scene.extra['client']
    revoked = _ok(client.post(f'/api/v2/certificates/{paired}/revoke',
                              json={'reason': 'certificateHold', 'revoke_related': False}))
    assert revoked['related_certificate_id'] is None
    unheld = _ok(client.post(f'/api/v2/certificates/{paired}/unhold', json={'unhold_related': False}))
    assert unheld['related_certificate_id'] is None


def test_pending_requests_and_signing_name_an_unreadable_partner_to_nobody(app, scene):  # noqa: F811
    client = scene.extra['client']
    csr_id = new_csr(client, 'scope-related-pending.example.test')
    _pair_with_cert2(app, scene, csr_id)
    rows = {row['id']: row for row in client.get('/api/v2/csrs?per_page=100').get_json()['data']}
    assert rows[csr_id]['related_certificate_id'] is None
    signed = _ok(client.post(f'/api/v2/csrs/{csr_id}/sign', json={'ca_id': scene.ca1, 'validity_days': 30}))
    assert signed['related_certificate_id'] is None


def test_a_key_upload_names_an_unreadable_partner_to_nobody(app, scene, paired):  # noqa: F811
    from models import db
    from utils.key_codec import load_pem_bytes
    with app.app_context():
        row = db.session.get(Certificate, paired)
        key_pem = load_pem_bytes(row.prv, context='test').decode()
        row.prv = None
        db.session.commit()
    uploaded = _ok(scene.extra['client'].post(f'/api/v2/certificates/{paired}/key', json={'key': key_pem}))
    assert uploaded['has_private_key'] and uploaded['related_certificate_id'] is None
