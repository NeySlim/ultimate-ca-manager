"""A key revoked as compromised, wherever the revocation came from (a replaced CA certificate, a CRL
deposited), and wherever it is asked for again (an approval request, its decision, a renewal)."""
import base64
import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from cryptography import x509

from models import CA, ApprovalRequest, Certificate, WebhookDelivery, db
from models.ca_previous_certificate import CAPreviousCertificate
from models.compromised_key import CompromisedKeyRecord
from services import compromised_keys
from services.compromised_keys import COMPROMISED_RENEWAL, PROBLEM_TYPE
from services.webhook_service import WebhookEndpoint
from tests.fixtures.ca_key_world import build_key_world, fingerprint, store_ca
from tests.fixtures.cross_pki import make_cert, new_key, pem
from tests.test_approval_ca_issuance import _cas, _held, _read, held, operator  # noqa: F401 - fixtures
from tests.test_external_crl_key_certificates import _crl, _upload
from utils.compromised_backfill import keep_revoked_keys
from utils.datetime_utils import utc_now
from utils.spki_digest import public_key_sha256

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture(autouse=True)
def _own_register(app):
    """The keys these tests revoke leave the register with them."""
    with app.app_context():
        before = {row.id for row in CompromisedKeyRecord.query.all()}
    yield
    with app.app_context():
        db.session.rollback()
        CompromisedKeyRecord.query.filter(CompromisedKeyRecord.id.notin_(before)).delete()
        db.session.commit()


@pytest.fixture
def world(app, auth_client):
    """I1 holds ``renewed`` and keeps the certificate it replaced."""
    w = build_key_world(app, served=True)
    r = auth_client.post(f'/api/v2/cas/{w.ca}/certificate', json={'pem_content': pem(w.renewed)})
    assert r.status_code == 200, r.data
    return w


def _kept(key):
    db.session.expire_all()
    return CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(key.public_key())).one_or_none()


def _burn(app, key):
    with app.app_context():
        db.session.add(CompromisedKeyRecord(public_key_sha256=public_key_sha256(key), source='external'))
        db.session.commit()


# --- where the key is learnt

def test_the_replaced_certificate_of_a_ca_leaves_its_key(app, auth_client, world):
    r = auth_client.post(f'/api/v2/cas/{world.ca}/revoke', json={'reason': 'keyCompromise', 'certificates': []})
    assert r.status_code == 200, r.data
    with app.app_context():
        CompromisedKeyRecord.query.filter_by(public_key_sha256=public_key_sha256(world.key.public_key())).delete()
        db.session.commit()  # the replaced certificate leaves it by itself
    r = auth_client.post(f'/api/v2/cas/{world.ca}/key-certificates/revoke', json={
        'reason': 'keyCompromise', 'certificates': [fingerprint(world.current)]})
    assert r.status_code == 200, r.data
    with app.app_context():
        kept = _kept(world.key)
        assert (kept.source, kept.cert_refid) == ('local', db.session.get(CA, world.ca).refid)


@pytest.mark.parametrize('root, listed', [('r1', 'current'), ('r2', 'by_r2')])
def test_a_deposited_crl_leaves_the_key_of_a_ca_certificate_it_lists(app, auth_client, world, root, listed):
    with app.app_context():
        db.session.get(CA, getattr(world, root)).prv = None
        db.session.commit()
    _upload(auth_client, getattr(world, root), _crl(world, root, [getattr(world, listed)]))
    with app.app_context():
        assert _kept(world.key) is not None


@pytest.mark.parametrize('known', [True, False])
def test_a_deposited_crl_leaves_the_key_of_a_certificate_held_here(app, auth_client, world, known):
    key = new_key()
    name, root_key = world.roots['r1']
    leaf = make_cert(f'crl-{world.tag}.example', key, name, root_key, ca=False, days=60)
    with app.app_context():
        root = db.session.get(CA, world.r1)
        root.prv = None
        if known:
            db.session.add(Certificate(
                refid=uuid.uuid4().hex, descr='crl leaf', caref=root.refid, source='imported',
                crt=base64.b64encode(pem(leaf).encode()).decode(), serial_number=str(leaf.serial_number),
                subject=leaf.subject.rfc4514_string(), issuer=leaf.issuer.rfc4514_string(),
                valid_from=utc_now(), valid_to=utc_now() + timedelta(days=60)))
        db.session.commit()
    _upload(auth_client, world.r1, _crl(world, 'r1', [leaf]))
    with app.app_context():
        assert (_kept(key) is not None) is known  # a CRL gives a serial number, not a key


def test_the_replaced_certificate_already_revoked_is_added_by_the_upgrade(app, world):
    with app.app_context():
        CAPreviousCertificate.query.filter_by(ca_id=world.ca).update({
            'revoked': True, 'revoked_at': utc_now(), 'revoke_reason': 'keyCompromise'})
        db.session.commit()
        assert _kept(world.key) is None  # written without the model, as an older version did
        keep_revoked_keys(db.session.connection())
        db.session.commit()
        kept = _kept(world.key)
        assert (kept.source, kept.cert_refid) == ('local', db.session.get(CA, world.ca).refid)


# --- where it is asked for again

def _subject_ca(app):
    key = new_key()
    cn = f'Burnt subject {uuid.uuid4().hex[:6]}'
    with app.app_context():
        return store_ca(make_cert(cn, key, cn, key), key, descr=cn).id, key.public_key()


def test_a_cross_signing_of_a_compromised_key_is_not_even_queued(app, operator, held):  # noqa: F811
    subject, key = _subject_ca(app)
    _burn(app, key)
    r = operator.post(f"/api/v2/cas/{held['id']}/cross-sign", json={'subject_ca_id': subject})
    assert r.status_code == 400 and r.get_json()['type'] == PROBLEM_TYPE, r.get_json()
    with app.app_context():
        assert ApprovalRequest.query.filter_by(ca_id=held['id']).count() == 0


def test_a_cross_signing_waiting_when_the_key_is_compromised_signs_nothing(app, auth_client, operator, held):  # noqa: F811
    from models.ca_cross_certificate import CACrossCertificate
    subject, key = _subject_ca(app)
    approval_id = _held(operator.post(f"/api/v2/cas/{held['id']}/cross-sign", json={'subject_ca_id': subject}))
    digest = _read(auth_client, approval_id)['request_summary']['terms']['digest']
    _burn(app, key)
    r = auth_client.post(f'/api/v2/approvals/{approval_id}/approve', json={'terms_digest': digest})
    assert 'compromised' in json.dumps(r.get_json()), r.get_json()
    with app.app_context():
        assert CACrossCertificate.query.filter_by(ca_id=subject).count() == 0


def test_an_intermediate_on_a_compromised_hsm_key_is_not_even_queued(app, operator, held):  # noqa: F811
    from services.ca.ca_creation import CACreationMixin
    from types import SimpleNamespace
    key, before = new_key(), _cas(app)
    _burn(app, key.public_key())
    from services import approval_gate
    from services.ca import ca_approval
    with app.app_context():
        user = SimpleNamespace(id=None, username='op', role='operator')
        with patch.object(CACreationMixin, '_resolve_signing_key',
                          staticmethod(lambda *a, **k: (key, None, SimpleNamespace(id=1, key_identifier='k', label='k')))), \
                patch.object(approval_gate, 'queue_if_approval_required') as queued, \
                pytest.raises(compromised_keys.CompromisedKey):
            ca_approval.queue_creation(user, db.session.get(CA, held['id']), {'CN': f'On burnt {uuid.uuid4().hex[:6]}'}, {
                'descr': 'x', 'key_type': 'EC-P256', 'validity_days': 10, 'hsm_key_id': 1})
        assert not queued.called
    assert _cas(app) == before


def test_no_renewal_answers_a_compromised_key_and_one_text_says_so(app, auth_client, create_cert, create_ca):
    ca = create_ca(cn=f'Renew burnt {uuid.uuid4().hex[:6]}')
    cert = create_cert(cn=f'burnt-{uuid.uuid4().hex[:6]}.example', ca_id=ca['id'])
    with app.app_context():
        row = db.session.get(Certificate, cert['id'])
        key = x509.load_pem_x509_certificate(base64.b64decode(row.crt)).public_key()
    _burn(app, key)
    r = auth_client.post(f"/api/v2/certificates/{cert['id']}/renew", json={})
    body = r.get_json()
    assert (r.status_code, body['type']) == (409, PROBLEM_TYPE), body
    assert body['message'].startswith(COMPROMISED_RENEWAL)


# --- what the other lots say of it

def test_the_failures_and_ca_alerts_reach_the_webhook_of_their_ca_only(app, create_ca):
    from services import webhook_service as ws
    mine, other = (create_ca(cn=f'Hook {side} {uuid.uuid4().hex[:5]}') for side in 'ab')
    with app.app_context():
        endpoint = WebhookEndpoint(name='mine', url='https://example.invalid/h', events='["*"]', enabled=True,
                                   ca_filter=db.session.get(CA, mine['id']).refid)
        db.session.add(endpoint)
        db.session.commit()
        eid = endpoint.id
        try:
            for ca_id in (mine['id'], other['id']):
                ca = db.session.get(CA, ca_id).to_dict()
                ws.emit_ca_expiring(ca, days_left=3, threshold_days=7)
                ws.emit_ca_expired(ca)
                ws.emit_cert_auto_renewal_failed({'id': 1, 'caref': ca['refid']}, 'x', ca_refid=ca['refid'])
                ws.emit_deployment_failed({'target': {}}, ca_refid=ca['refid'])
            seen = [d.event_type for d in WebhookDelivery.query.filter_by(endpoint_id=eid).order_by(WebhookDelivery.id)]
            assert seen == ['ca.expiring', 'ca.expired', 'certificate.auto_renewal_failed', 'deployment.failed']
        finally:
            db.session.rollback()
            WebhookDelivery.query.filter_by(endpoint_id=eid).delete()
            WebhookEndpoint.query.filter_by(id=eid).delete()
            db.session.commit()


def test_a_previous_version_names_its_record_and_no_other_replacement(app, auth_client):
    """The sheet says one thing: replaced by its record, not renewed by a client nor replaced by name."""
    tag = uuid.uuid4().hex[:8]
    with app.app_context():
        def row(days, **columns):
            made = Certificate(refid=uuid.uuid4().hex, descr=tag, source='acme_client', subject_cn=f'{tag}.example',
                               subject=f'CN={tag}.example', san_dns=f'["{tag}.example"]', crt='eA==',
                               serial_number=str(uuid.uuid4().int >> 8), valid_from=utc_now(),
                               valid_to=utc_now() + timedelta(days=days), **columns)
            db.session.add(made)
            db.session.commit()
            return made.id
        current = row(60)
        old = row(10, version_of_id=current, archived=True)
        plain = row(10)
    said = {cid: auth_client.get(f'/api/v2/certificates/{cid}').get_json()['data'] for cid in (old, plain)}
    assert (said[old]['current_version']['id'], said[old]['replaced_by_id'], said[old]['client_renews']) == (
        current, None, False)
    assert (said[plain]['current_version'], said[plain]['replaced_by_id']) == (None, current)
