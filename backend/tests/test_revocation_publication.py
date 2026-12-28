"""One answer for where a revocation stands: the revocation's reply, the detail pages, the audit, the work
queue, the CRL list and the scheduler's report all say it, and a CRL that cannot be signed names its cause."""
import json
import uuid

import pytest
from cryptography import x509

from models import CA, AuditLog, Certificate, RevokedSerial, db
from models.crl import CRLMetadata
from services.crl import CRLService, generation
from services.crl_scheduler_task import CRLSchedulerTask
from services.hsm.base_provider import HsmError
from tests.conftest import get_json

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')
CAS, CERTS, QUEUE = '/api/v2/cas', '/api/v2/certificates', '/api/v2/dashboard/queue'


def _post(client, path, body=None):
    return client.post(path, data=json.dumps(body or {}), content_type='application/json')


@pytest.fixture
def issuer(app, create_ca):
    """An online CA that distributes its CRL, its OCSP responder off."""
    return _publishing(app, create_ca)


def _publishing(app, create_ca, ocsp=False):
    ca = create_ca(cn=f'Publishes {uuid.uuid4().hex[:8]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled, row.ocsp_enabled = True, ocsp
        db.session.commit()
        CRLService.generate_crl(ca['id'])
    return ca


@pytest.fixture
def broken(monkeypatch):
    """``broken(ca_id, exception)``: the key of these CAs does not sign."""
    real, down = generation._signing_key_for, {}

    def load(ca, cert):
        if ca.id in down:
            raise down[ca.id]
        return real(ca, cert)
    monkeypatch.setattr(generation, '_signing_key_for', load)
    return lambda ca_id, exc=None: down.__setitem__(ca_id, exc or HsmError('PIN 1234 refused')) \
        if exc is not False else down.pop(ca_id)


def _queue(client, ca_id, kind='revocation_unpublished'):
    items = get_json(client.get(QUEUE, query_string={'kind': kind, 'limit': 100}))['data']['items']
    return next((i for i in items if i['id'] == ca_id), None)


def _detail(client, cert_id):
    return get_json(client.get(f'{CERTS}/{cert_id}'))['data']


def _audits(app, action, resource_id, kind='ca'):
    with app.app_context():
        return [a.details for a in AuditLog.query.filter_by(
            action=action, resource_type=kind, resource_id=str(resource_id))]


def test_a_published_revocation_says_so_everywhere(app, auth_client, issuer, create_cert):
    cert = create_cert(ca_id=issuer['id'])
    assert _detail(auth_client, cert['id'])['revocation_publication'] is None
    body = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'superseded'}))
    assert body['message'] == 'Certificate revoked successfully'
    assert body['data']['revocation_publication']['status'] == 'published'
    assert body['data']['revocation_publication']['crl'] == 'listed'
    assert _detail(auth_client, cert['id'])['revocation_publication']['status'] == 'published'
    assert _queue(auth_client, issuer['id']) is None
    assert _audits(app, 'revocation_not_published', cert['id'], 'certificate') == []


def test_an_unsigned_crl_is_said_with_its_cause_until_a_crl_lists_the_serial(
        app, auth_client, issuer, create_cert, broken):
    cert = create_cert(ca_id=issuer['id'])
    broken(issuer['id'])
    body = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'keyCompromise'}))
    told = body['data']['revocation_publication']
    assert (told['status'], told['crl'], told['cause']) == ('pending', 'missing', 'hsm_unreachable')
    assert 'successfully' not in body['message'] and 'not published' in body['message']
    assert 'Check the HSM provider' in body['message'] and '1234' not in body['message']
    assert _detail(auth_client, cert['id'])['revocation_publication'] == told
    assert len(_audits(app, 'revocation_not_published', cert['id'], 'certificate')) == 1
    item = _queue(auth_client, issuer['id'])
    assert (item['tier'], item['count'], item['cause']) == ('critical', 1, 'hsm_unreachable')
    assert _queue(auth_client, issuer['id'], 'crl_due') is None
    crl = next(c for c in get_json(auth_client.get('/api/v2/crl'))['data'] if c['ca_id'] == issuer['id'])
    assert (crl['unlisted_revocations'], crl['signing_block']) == (1, 'hsm_unreachable')
    # The CRL asked for by hand says why too, and is audited
    r = _post(auth_client, f"/api/v2/crl/{issuer['id']}/regenerate")
    assert r.status_code == 500 and 'HSM' in get_json(r)['message'] and '1234' not in get_json(r)['message']
    assert _audits(app, 'crl_generation_failed', issuer['id'])
    broken(issuer['id'], False)
    assert _post(auth_client, f"/api/v2/crl/{issuer['id']}/regenerate").status_code == 200
    assert _detail(auth_client, cert['id'])['revocation_publication']['status'] == 'published'
    assert _queue(auth_client, issuer['id']) is None
    with app.app_context():
        assert db.session.get(CA, issuer['id']).crl_failure is None


def test_a_key_that_does_not_sign_answers_no_ocsp_either(app, auth_client, create_ca, create_cert, broken):
    issuer = _publishing(app, create_ca, ocsp=True)
    cert = create_cert(ca_id=issuer['id'])
    broken(issuer['id'])
    told = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'superseded'}))
    told = told['data']['revocation_publication']
    assert (told['status'], told['ocsp'], told['cause']) == ('pending', 'unavailable', 'hsm_unreachable')


def test_ocsp_alone_is_partial_while_the_crl_misses_the_serial(app, auth_client, create_ca, create_cert, broken):
    issuer = _publishing(app, create_ca, ocsp=True)
    cert = create_cert(ca_id=issuer['id'])
    broken(issuer['id'], RuntimeError('disk'))
    told = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'superseded'}))
    assert told['data']['revocation_publication']['status'] == 'partial'
    assert told['data']['revocation_publication']['cause'] == 'signing_error'
    assert 'OCSP answers it, but the CRL does not list it' in told['message']


def test_a_ca_that_distributes_nothing_says_so(app, auth_client, create_ca, create_cert):
    ca = create_ca(cn=f'Silent {uuid.uuid4().hex[:8]}')
    with app.app_context():
        row = db.session.get(CA, ca['id'])
        row.cdp_enabled = row.ocsp_enabled = False
        db.session.commit()
    cert = create_cert(ca_id=ca['id'])
    told = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'superseded'}))
    assert (told['data']['revocation_publication']['status'],
            told['data']['revocation_publication']['cause']) == ('pending', 'not_served')


def test_a_bulk_revocation_groups_what_is_not_published(app, auth_client, issuer, create_cert, broken):
    ids = [create_cert(ca_id=issuer['id'])['id'] for _ in range(2)]
    broken(issuer['id'])
    body = get_json(_post(auth_client, f'{CERTS}/bulk/revoke', {'ids': ids, 'reason': 'superseded'}))
    groups = body['data']['unpublished']
    assert [(g['cause'], sorted(g['ids'])) for g in groups] == [('hsm_unreachable', sorted(ids))]
    assert '2 not published' in body['message']


def test_a_ca_revoked_under_an_offline_root_waits_and_goes_out_with_its_return(app, auth_client, issuer):
    r = _post(auth_client, CAS, {
        'type': 'intermediate', 'parentCAId': issuer['id'], 'commonName': f'Sub {uuid.uuid4().hex[:8]}',
        'organization': 'Test Org', 'country': 'US', 'state': 'CA', 'locality': 'City', 'keyType': 'RSA',
        'keySize': 2048, 'validityYears': 5, 'hashAlgorithm': 'sha256'})
    sub = get_json(r)['data']
    password = 'Offline-Key-Pass-42!'
    assert _post(auth_client, f"{CAS}/{issuer['id']}/offline", {'password': password}).status_code == 200
    body = get_json(_post(auth_client, f"{CAS}/{sub['id']}/revoke", {'reason': 'cessationOfOperation'}))
    told = body['data']['revocation_publication']
    assert (told['status'], told['cause'], told['ca_id']) == ('pending', 'ca_offline', issuer['id'])
    assert 'not fully published' in body['message'] and 'offline' in body['message']
    assert get_json(auth_client.get(f"{CAS}/{sub['id']}"))['data']['revocation_publication'] == told
    assert _queue(auth_client, issuer['id'])['cause'] == 'ca_offline'
    assert len(_audits(app, 'revocation_not_published', sub['id'])) == 1
    named = get_json(auth_client.get(f"{CAS}/{issuer['id']}/crl/missing"))['data']['items']
    assert [(i['kind'], i['id']) for i in named] == [('ca', sub['id'])]
    back = _post(auth_client, f"{CAS}/{issuer['id']}/restore", {'password': password})
    assert back.status_code == 200, back.data[:300]
    assert get_json(back)['data']['revocations_published'] == 1
    assert get_json(auth_client.get(f"{CAS}/{sub['id']}"))['data']['revocation_publication']['status'] == 'published'
    assert _queue(auth_client, issuer['id']) is None


def test_the_hourly_pass_reports_the_ca_that_failed_and_serves_the_others(
        app, auth_client, create_ca, create_cert, broken):
    first, second = _publishing(app, create_ca), _publishing(app, create_ca)
    broken(first['id'])
    with app.app_context():
        names = {ca['id']: db.session.get(CA, ca['id']).descr for ca in (first, second)}
        for ca in (first, second):
            db.session.add(RevokedSerial(
                caref=db.session.get(CA, ca['id']).refid, serial_number='4242', revoke_reason='keyCompromise',
                valid_to=db.session.get(CA, ca['id']).valid_to))
        db.session.commit()
        outcome = CRLSchedulerTask.execute()
        served = CRLMetadata.query.filter_by(ca_id=second['id']).order_by(CRLMetadata.crl_number.desc()).first()
        assert 4242 in {e.serial_number for e in x509.load_der_x509_crl(served.crl_der)}
    assert outcome['status'] == 'failed'
    assert names[first['id']] in outcome['reason'] and 'hsm_unreachable' in outcome['reason']
    assert names[second['id']] not in outcome['reason'] and '1234' not in outcome['reason']


def test_a_newer_crl_that_still_misses_the_serial_clears_nothing(app, auth_client, issuer, create_cert, broken):
    """The alert reads the serials, not the dates: a CRL signed later without the entry is not enough."""
    cert = create_cert(ca_id=issuer['id'])
    broken(issuer['id'])
    _post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'keyCompromise'})
    with app.app_context():
        from datetime import timedelta
        from utils.datetime_utils import utc_now
        row = CRLMetadata.query.filter_by(ca_id=issuer['id']).order_by(CRLMetadata.crl_number.desc()).first()
        row.this_update = utc_now() + timedelta(minutes=5)
        db.session.commit()
        assert CRLSchedulerTask.should_regenerate_crl(issuer['id'])[0] is True
    assert _queue(auth_client, issuer['id'])['count'] == 1
    coverage = get_json(auth_client.get('/api/v2/dashboard/revocation', query_string={'limit': 100}))['data']
    assert coverage['incomplete'] >= 1
    assert next(i for i in coverage['items'] if i['ca_id'] == issuer['id'])['state'] == 'incomplete'


def test_a_cross_certificate_revocation_says_where_it_stands(app, auth_client, issuer, create_ca, broken):
    from models.ca_cross_certificate import CACrossCertificate
    subject = create_ca(cn=f'Crossed {uuid.uuid4().hex[:8]}')
    with app.app_context():
        row = db.session.get(CA, issuer['id'])
        own = db.session.get(CA, subject['id'])
        cross = CACrossCertificate(ca_id=own.id, crt=own.crt, fingerprint_sha256=uuid.uuid4().hex, subject=own.subject,
                                   issuer=row.subject, issuer_caref=row.refid, serial_number='777001',
                                   valid_to=row.valid_to)
        db.session.add(cross)
        db.session.commit()
        xid = cross.id
    broken(issuer['id'])
    r = _post(auth_client, f"{CAS}/{subject['id']}/cross-certificates/{xid}/revoke", {'reason': 'superseded'})
    assert r.status_code == 200, r.data[:300]
    assert get_json(r)['data']['revocation_publication']['cause'] == 'hsm_unreachable'
    assert _audits(app, 'crl_auto_generation_failed', issuer['id'])


def test_the_certificate_row_tells_what_an_expired_revocation_does(app, auth_client, issuer, create_cert):
    """Listed on the CRL issued after its expiry, then gone: nothing is left to publish."""
    from datetime import timedelta
    from utils.datetime_utils import utc_now
    cert = create_cert(ca_id=issuer['id'])
    _post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'superseded'})
    with app.app_context():
        past = utc_now() - timedelta(minutes=1)
        db.session.get(Certificate, cert['id']).valid_to = past
        RevokedSerial.query.filter_by(certificate_id=cert['id']).update({'valid_to': past})
        db.session.commit()
        for _ in range(2):
            CRLService.generate_crl(issuer['id'])
    assert _queue(auth_client, issuer['id']) is None
    assert _detail(auth_client, cert['id'])['revocation_publication'] is None


def test_noting_a_failure_commits_nothing_of_the_work_that_failed(app, issuer):
    from services.crl.failures import note_failure
    with app.app_context():
        ca = db.session.get(CA, issuer['id'])
        name, ca.descr = ca.descr, 'half done'
        db.session.flush()
        note_failure(ca.id, RuntimeError('signing stopped'))
        db.session.rollback()
        ca = db.session.get(CA, issuer['id'])
        assert (ca.descr, ca.crl_failure) == (name, 'signing_error')


def _with_responder(app, ca_id):
    """A real delegated responder of the CA, assigned."""
    from cryptography.hazmat.primitives.asymmetric import rsa
    from models import SystemConfig
    from services.hsm.ca_key_loader import get_ca_signing_key
    from tests.test_ocsp_service import TestDelegatedResponderStrictness, _delegated_certificate, _load_x509
    with app.app_context():
        ca = db.session.get(CA, ca_id)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cert = _delegated_certificate(_load_x509(ca), get_ca_signing_key(ca), key)
        row = TestDelegatedResponderStrictness._store(ca, cert, key, f'responder-{uuid.uuid4().hex[:8]}')
        db.session.add(SystemConfig(key=f'ocsp_responder_cert_{ca_id}', value=str(row.id)))
        db.session.commit()


@pytest.mark.parametrize('assigned', [True, False])
def test_the_delegated_responder_of_an_offline_ca_answers(app, auth_client, create_ca, create_cert, assigned):
    """What the responder really says decides what the revocation's answer says."""
    from services.ocsp_service import OCSPService
    ca = _publishing(app, create_ca, ocsp=True)
    cert = create_cert(ca_id=ca['id'])
    if assigned:
        _with_responder(app, ca['id'])
    with app.app_context():
        db.session.get(CA, ca['id']).offline = True
        db.session.commit()
    body = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'keyCompromise'}))
    told = body['data']['revocation_publication']
    with app.app_context():
        serial = int(db.session.get(Certificate, cert['id']).serial_number)
        answer = OCSPService().generate_response(db.session.get(CA, ca['id']), serial)[1]
    if assigned:
        assert (answer, told['status'], told['ocsp'], told['cause']) == ('revoked', 'partial', 'answers', 'ca_offline')
        assert 'OCSP answers it' in body['message'] and 'still accept' not in body['message']
    else:
        assert answer != 'revoked' and (told['status'], told['ocsp']) == ('pending', 'unavailable')


def test_a_failed_crl_no_client_reads_does_not_silence_the_responder(app, auth_client, create_ca, create_cert, broken):
    """OCSP only: a CRL asked for by hand during an outage says nothing of the responder once the key is back."""
    ca = _publishing(app, create_ca, ocsp=True)
    with app.app_context():
        db.session.get(CA, ca['id']).cdp_enabled = False
        CRLMetadata.query.filter_by(ca_id=ca['id']).delete()
        db.session.commit()
    broken(ca['id'])
    assert _post(auth_client, f"/api/v2/crl/{ca['id']}/regenerate").status_code == 500
    broken(ca['id'], False)
    cert = create_cert(ca_id=ca['id'])
    body = get_json(_post(auth_client, f"{CERTS}/{cert['id']}/revoke", {'reason': 'superseded'}))
    assert body['data']['revocation_publication']['status'] == 'published'
    assert _audits(app, 'revocation_not_published', cert['id'], 'certificate') == []


@pytest.mark.parametrize('exc,after', [(RuntimeError('list'), 'signing_error'), (HsmError('down'), None)])
def test_a_delta_does_not_stand_for_the_complete_crl(app, issuer, broken, exc, after):
    """A signed delta proves the key signs, nothing else: the cause of the complete CRL's failure stays."""
    with app.app_context():
        db.session.get(CA, issuer['id']).delta_crl_enabled = True
        db.session.commit()
        broken(issuer['id'], exc)
        with pytest.raises(type(exc)):
            CRLService.generate_crl(issuer['id'])
        broken(issuer['id'], False)
        CRLService.generate_delta_crl(issuer['id'])
        db.session.expire_all()
        assert db.session.get(CA, issuer['id']).crl_failure == after


@pytest.mark.parametrize('exc,noted', [(RuntimeError('delta'), None), (HsmError('down'), 'hsm_unreachable')])
def test_a_failed_delta_says_nothing_of_the_complete_crl(app, issuer, broken, exc, noted):
    with app.app_context():
        db.session.get(CA, issuer['id']).delta_crl_enabled = True
        db.session.commit()
        broken(issuer['id'], exc)
        with pytest.raises(type(exc)):
            CRLService.generate_delta_crl(issuer['id'])
        db.session.expire_all()
        assert db.session.get(CA, issuer['id']).crl_failure == noted
